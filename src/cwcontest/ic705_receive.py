"""IC-705 USB CI-V read-only receive diagnostics (factory CI-V address A4h).

The only commands emitted here are explicit CI-V *reads*. No remote settings,
keying, PTT, CW message, power-on or transmission commands are issued.
The RF power register is a *relative setting*, not calibrated watts.
"""
from __future__ import annotations

from dataclasses import dataclass
from queue import Queue
from threading import Event, Thread
from typing import Callable

from .ic7300 import CIVError, IC7300

IC705_ADDRESS = 0xA4
READS = {
    "s_meter": bytes.fromhex("15 02"),
    "cw_pitch": bytes.fromhex("14 09"),
    "key_speed": bytes.fromhex("14 0C"),
    "rf_setting": bytes.fromhex("14 0A"),
    "break_in": bytes.fromhex("16 47"),
    "tx_status": bytes.fromhex("1C 00"),
}


def decode_decimal_bcd_0255(payload: bytes) -> int:
    """Two big-endian decimal BCD bytes (e.g. 01 28 -> 128)."""
    if len(payload) != 2:
        raise CIVError("IC-705: two decimal BCD bytes required")
    digits = []
    for byte in payload:
        if (byte & 0xF) > 9 or (byte >> 4) > 9:
            raise CIVError("IC-705: invalid BCD in meter/setting reply")
        digits.append(f"{byte:02X}")
    value = int("".join(digits), 10)
    if value > 255:
        raise CIVError("IC-705: relative setting out of 0..255 range")
    return value


@dataclass(frozen=True)
class IC705Snapshot:
    frequency_hz: int
    mode: str
    s_meter_raw: int | None = None
    cw_pitch_raw: int | None = None
    key_speed_raw: int | None = None
    rf_setting_raw: int | None = None
    break_in: int | None = None
    tx_status: int | None = None
    warnings: tuple[str, ...] = ()

    @property
    def cw_pitch_approx_hz(self) -> int | None:
        # IC-705 guide says 0000=300Hz / 0128=600Hz / 0255=900Hz.
        # It also mentions 5Hz steps; treat conversion as an approximation.
        if self.cw_pitch_raw is None:
            return None
        if self.cw_pitch_raw <= 128:
            return round(300 + 300 * self.cw_pitch_raw / 128)
        return round(600 + 300 * (self.cw_pitch_raw - 128) / 127)

    @property
    def key_speed_approx_wpm(self) -> float | None:
        return None if self.key_speed_raw is None else round(6 + 42 * self.key_speed_raw / 255, 1)


def read_ic705_snapshot(rig: IC7300) -> IC705Snapshot:
    """Read frequency/mode mandatorily, then supported optional telemetry.

    Unknown/unsupported optional commands must not lose successful frequency
    acquisition. Caller must identify the transceiver with 19 00 first.
    """
    frequency = rig.read_frequency_hz()
    mode = rig.read_mode()
    values: dict[str, int | None] = {}
    warnings = []
    for key, request in READS.items():
        try:
            payload = rig._transaction(request, request)
            if key in {"s_meter", "cw_pitch", "key_speed", "rf_setting"}:
                values[key] = decode_decimal_bcd_0255(payload)
            else:
                if len(payload) != 1 or payload[0] not in ({0, 1, 2} if key == "break_in" else {0, 1}):
                    raise CIVError(f"invalid {key} reply")
                values[key] = payload[0]
        except (CIVError, ValueError) as exc:
            values[key] = None
            warnings.append(f"{key}: {exc}")
    return IC705Snapshot(frequency_hz=frequency, mode=mode,
                         s_meter_raw=values["s_meter"], cw_pitch_raw=values["cw_pitch"],
                         key_speed_raw=values["key_speed"], rf_setting_raw=values["rf_setting"],
                         break_in=values["break_in"], tx_status=values["tx_status"],
                         warnings=tuple(warnings))


@dataclass(frozen=True)
class IC705Event:
    kind: str
    message: str = ""
    snapshot: IC705Snapshot | None = None


class IC705ProbeMonitor:
    """Single-owner serial worker; GUI gets events from a queue, never I/O."""

    def __init__(self, port: str, events: Queue[IC705Event], *,
                 baud: int = 115200, address: int = IC705_ADDRESS,
                 interval: float = 2.0,
                 opener: Callable[..., IC7300] | None = None):
        if not port or not port.upper().startswith("COM") or not port[3:].isdigit():
            raise ValueError("USB Serial Port A のCOM番号を指定してください")
        if baud not in (9600, 19200, 38400, 57600, 115200):
            raise ValueError("未対応のCI-V通信速度です")
        if address in (0, 0xE0, 0xFD, 0xFE) or not 1 <= address <= 255:
            raise ValueError("CI-Vアドレスが不正です")
        self.port = port.upper()
        self.baud = baud
        self.address = address
        self.events = events
        self.interval = max(0.5, interval)
        self.opener = opener or IC7300.open_port
        self.stop_event = Event()
        self.thread: Thread | None = None

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = Thread(target=self._run, daemon=True, name="IC705-CIV-RX-ONLY")
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def _run(self) -> None:
        try:
            with self.opener(self.port, baud=self.baud, radio_address=self.address) as rig:
                detected = rig.read_transceiver_id()
                if detected != IC705_ADDRESS:
                    raise CIVError(f"19 00が{detected:02X}hを返しました。IC-705のID A4hではありません")
                self.events.put(IC705Event("identified", f"IC-705 ID A4h / {self.port}"))
                while not self.stop_event.is_set():
                    snap = read_ic705_snapshot(rig)
                    self.events.put(IC705Event("snapshot", snapshot=snap))
                    if self.stop_event.wait(self.interval):
                        break
        except Exception as exc:
            self.events.put(IC705Event("error", str(exc)))
        finally:
            self.events.put(IC705Event("stopped", "CI-V監視終了"))
