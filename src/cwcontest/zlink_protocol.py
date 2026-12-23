"""Z-Link text protocol pilot, independently implemented from zLog 3.0.5.1.

Domestic JST contests only. No rig/spot/chat/remote-control operations.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
import re

from .contest_radio import infer_band
from .core import CALL_RE, JST, QSO, RST_RE

HEADER = "#ZLOG# "
EPOCH = datetime(1899, 12, 30, tzinfo=JST)
BANDS = ("1.9", "3.5", "7", "10", "14", "18", "21", "24", "28", "50",
         "144", "430", "1200", "2400", "5600", "10G", "104G", "24G",
         "47G", "77G", "135G", "248G")
MODES = ("CW", "SSB", "FM", "AM", "RTTY", "FT4", "FT8", "OTHER", "DV")
POWERS = "PLMH"
MAX_QSO_ID = 1_599_999_999
MAX_FRAME = 4096
MAX_ZLOG_LINE = 255


class ZLinkError(ValueError):
    pass


def _safe(value: str) -> str:
    if not isinstance(value, str) or any(ord(x) < 32 or ord(x) == 127 for x in value):
        raise ZLinkError("Z-Link field contains a control character")
    return value


def _integer(s: str, low: int, high: int) -> int:
    if not re.fullmatch(r"[0-9]{1,10}", s):
        raise ZLinkError("Invalid Z-Link integer")
    n = int(s)
    if not low <= n <= high:
        raise ZLinkError("Z-Link integer outside permitted range")
    return n


def parse_id(value: str) -> int:
    return _integer(value, 1, MAX_QSO_ID)


def _parse_time(value: str) -> datetime:
    try:
        days = Decimal(value)
        if not days.is_finite() or not 36526 <= days < 73416:  # 2000–2100
            raise ValueError
        # Decimal instead of binary float. Round to whole seconds for exchange identity.
        return EPOCH + timedelta(seconds=int((days * 86400).to_integral_value()))
    except (ValueError, InvalidOperation, OverflowError) as exc:
        raise ZLinkError("Invalid Delphi JST timestamp") from exc


def _format_time(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() != JST.utcoffset(None):
        raise ZLinkError("Domestic Z-Link requires JST")
    delta = value.replace(microsecond=0) - EPOCH
    return format(Decimal(delta.days) + Decimal(delta.seconds) / 86400, ".12f")


def _frequency(value: str) -> int | None:
    if value == "":
        return None
    if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,4})?", value):
        raise ZLinkError("Invalid Z-Link kHz frequency")
    hz = Decimal(value) * 1000
    # zLog supports sub-Hz decimal kHz: round only for the internal Hz view.
    if hz <= 0:
        raise ZLinkError("Invalid Z-Link kHz frequency")
    return int(hz.to_integral_value())


def _join(fields: tuple[str, ...]) -> str:
    # Delphi TStringList StrictDelimiter uses a tilde separator and doubled
    # double-quotes. Quote empty values as well; they are semantically empty.
    return "~".join('"' + v.replace('"', '""') + '"' if
                    (not v or "~" in v or '"' in v or any(c.isspace() for c in v))
                    else v for v in fields)


@dataclass(frozen=True)
class WireQSO:
    fields: tuple[str, ...]

    def __post_init__(self):
        f = self.fields
        if len(f) != 31 or f[0] != "ZLOGQSODATA:":
            raise ZLinkError("Expected the 31-field ZLOGQSODATA format")
        for value in f:
            _safe(value)
        _parse_time(f[1])
        if not CALL_RE.fullmatch(f[2]) or len(f[2]) > 12:
            raise ZLinkError("Invalid remote callsign")
        for k, size in ((3, 30), (4, 30), (11, 30), (12, 30),
                        (16, 14), (17, 64), (27, 32)):
            if len(f[k].encode("cp932")) > size:
                raise ZLinkError("Z-Link text field too long")
        for k in (5, 6):
            _integer(f[k], 1, 599)
        for k, low, high in ((7, 0, 2_147_483_647), (8, 0, len(MODES)-1),
                            (9, 0, len(BANDS)-1), (10, 0, 10), (15, 0, 255),
                            (20, 0, 255), (21, 0, 15), (22, 0, 2_147_483_647),
                            (23, 0, 2_147_483_647), (29, 0, 2)):
            _integer(f[k], low, high)
        for k in (13, 14, 18, 19, 26, 28, 30):
            if f[k] not in {"0", "1", ""}:
                raise ZLinkError("Invalid Z-Link boolean")
        parse_id(f[24])
        _frequency(f[25])

    @classmethod
    def parse(cls, payload: str) -> WireQSO:
        _safe(payload)
        try:
            fields = next(csv.reader([payload], delimiter="~", quotechar='"', strict=True))
        except (csv.Error, StopIteration) as exc:
            raise ZLinkError("Malformed Z-Link QSO") from exc
        return cls(tuple(fields))

    @property
    def id(self) -> int:
        return parse_id(self.fields[24])

    @property
    def base(self) -> int:
        return self.id // 100

    @property
    def pcname(self) -> str:
        return self.fields[27]

    @property
    def operator(self) -> str:
        return self.fields[16]

    @property
    def frequency_hz(self) -> int | None:
        return _frequency(self.fields[25])

    @property
    def qso(self) -> QSO:
        f = self.fields
        return QSO(_parse_time(f[1]), BANDS[int(f[9])], MODES[int(f[8])],
                   f[2], f[5], f[3], f[6], f[4], f[30] != "1")

    @property
    def identity(self) -> tuple:
        # Scoring, multiplier, flags associated with scoring may be recalculated
        # by a server. Exchange, origin, frequency and full revision must match.
        return (self.id, self.qso, self.frequency_hz, self.pcname, self.operator,
                int(self.fields[21]), self.fields[18] == "1")

    def payload(self) -> str:
        return _join(self.fields)

    @classmethod
    def from_local(cls, qso: QSO, *, qso_id: int, serial: int, tx: int,
                   operator: str, pcname: str, cq: bool,
                   frequency_hz: int | None) -> WireQSO:
        if (not qso.completed or qso.mode != "CW" or qso.band not in BANDS
                or not RST_RE.fullmatch(qso.sent_rst) or not RST_RE.fullmatch(qso.rcvd_rst)
                or not re.fullmatch(r"[0-9]+[PLMH]", qso.sent_nr)
                or not re.fullmatch(r"[0-9]+[PLMH]", qso.rcvd_nr)):
            raise ZLinkError("Only completed domestic CW QSO can be transmitted")
        if qso_id % 100 != 0 or qso_id // 100_000_000 != tx:
            raise ZLinkError("QSO ID must match TX and start at revision 00")
        if frequency_hz is not None and infer_band(frequency_hz) != qso.band:
            raise ZLinkError("Local QSO frequency does not match band")
        frequency = "" if frequency_hz is None else format(Decimal(frequency_hz)/1000, ".3f")
        f = ("ZLOGQSODATA:", _format_time(qso.time_jst), qso.callsign, qso.sent_nr,
             qso.rcvd_nr, qso.sent_rst, qso.rcvd_rst, str(serial),
             "0", str(BANDS.index(qso.band)), str(POWERS.index(qso.sent_nr[-1])),
             qso.rcvd_nr[:-1], "", "0", "0", "1", operator, "",
             "1" if cq else "0", "0", "0", str(tx), "500", "0", str(qso_id),
             frequency, "0", pcname, "0", "0", "0")
        result = cls(f)
        encode_command("PUTQSO", result.payload())
        return result


def encode_command(command: str, payload: str = "") -> bytes:
    if not re.fullmatch(r"[A-Z0-9-]+", command):
        raise ZLinkError("Invalid Z-Link command")
    line = HEADER + command + (" " + _safe(payload) if payload else "")
    try:
        data = line.encode("cp932", errors="strict")
    except UnicodeError as exc:
        raise ZLinkError("Z-Link field is not CP932 encodable") from exc
    # zLog's receive path truncates at 255 characters. Use the stricter byte limit.
    if len(data) > MAX_ZLOG_LINE:
        raise ZLinkError("Z-Link command exceeds 255 bytes")
    return data + b"\r\n"


class FrameReader:
    """CRLF-delimited incremental byte framing; never process partial commands."""
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data: bytes) -> list[tuple[str, str]]:
        self.buffer.extend(data)
        output = []
        while (end := self.buffer.find(b"\r\n")) >= 0:
            if end > MAX_FRAME:
                raise ZLinkError("Z-Link frame too long")
            raw = bytes(self.buffer[:end])
            del self.buffer[:end+2]
            if not raw:
                continue
            try:
                line = _safe(raw.decode("cp932", errors="strict"))
            except UnicodeError as exc:
                raise ZLinkError("Invalid CP932 frame") from exc
            # Non-protocol notices are ignored, never interpreted as commands.
            if not line.startswith(HEADER):
                continue
            command, _, payload = line[len(HEADER):].partition(" ")
            if not re.fullmatch(r"[A-Z0-9-]+", command):
                raise ZLinkError("Malformed command header")
            output.append((command, payload))
        if len(self.buffer) > MAX_FRAME:
            raise ZLinkError("Unterminated Z-Link frame")
        return output
