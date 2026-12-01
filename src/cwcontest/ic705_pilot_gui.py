"""IC-705 standalone receive verification window: no QSO settings or RF TX.

Requires the operator to choose USB Serial Port A (CI-V) and USB Audio input.
Serial/audio operations run on worker threads; all Tk updates are GUI-thread only.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import ttk, messagebox

from .audio_usb import capture_wav, list_devices, convert_wav_48k_to_16k
from .desktop_data import DesktopStorage
from .ic705_receive import IC705Event, IC705ProbeMonitor, IC705Snapshot
from .receive_monitor import AudioDecodeMonitor, ReceiveUpdate, decode_file


def com_port_options() -> list[tuple[str, str]]:
    """List hardware ports without opening them. Never selects Serial Port B."""
    try:
        from serial.tools import list_ports
    except ImportError as exc:
        raise RuntimeError("pyserialがインストールされていません") from exc
    return [(str(p.device).upper(), str(p.description)) for p in list_ports.comports()]


def choose_port_a(ports: list[tuple[str, str]]) -> str:
    matches = [name for name, desc in ports if "IC-705" in desc.upper() and
               ("PORT A" in desc.upper() or "(CI-V)" in desc.upper())]
    return matches[0] if len(matches) == 1 else ""


class IC705ReceivePilotWindow:
    """Independent radio/audio verification; NO contest configuration needed."""

    def __init__(self, parent: tk.Misc, storage: DesktopStorage | None = None):
        self.window = tk.Toplevel(parent)
        self.window.title("IC-705 USB CW受信検証 [送信機能なし]")
        self.window.geometry("880x740")
        self.store = storage or DesktopStorage()
        root = Path(self.store.base_dir) / "ic705_receive"
        root.mkdir(parents=True, exist_ok=True)
        self.base = root
        self.trace_path = root / ("rx_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".jsonl")
        self.trace = self.trace_path.open("x", encoding="utf-8")
        self._closing = False
        self.radio: IC705ProbeMonitor | None = None
        self.audio: AudioDecodeMonitor | None = None
        self.last_snapshot: IC705Snapshot | None = None
        self.recording = False
        self.radio_events: Queue[IC705Event] = Queue()
        self.audio_events: Queue[ReceiveUpdate] = Queue()
        self.record_events: Queue[tuple[str, str, str]] = Queue()
        self.ports: dict[str, str] = {}
        self.audio_devices: dict[str, int] = {}
        self.port = tk.StringVar(value="")
        self.baud = tk.StringVar(value="115200")
        self.address = tk.StringVar(value="A4")
        self.audio_device = tk.StringVar(value="")
        self.tone = tk.StringVar(value="700")
        self.record_seconds = tk.StringVar(value="20")
        self.radio_info = tk.StringVar(value="無線機未確認 / USB Serial Port A (CI-V) を選択")
        self.radio_extra = tk.StringVar(value="Sメーター -- / CWピッチ -- / 速度 -- / TX --")
        self.audio_info = tk.StringVar(value="USB Audio未接続・送信機能なし")
        self._build()
        self._record("session_start", radio="IC-705", rf_transmission=False)
        self.refresh_ports()
        self.refresh_audio()
        self.window.after(200, self._poll)
        self.window.protocol("WM_DELETE_WINDOW", self.close)

    def _build(self):
        root = ttk.Frame(self.window, padding=12)
        root.pack(fill="both", expand=True)
        ttk.Label(root, text="IC-705 USB受信・CW復号 実機検証", font=("Yu Gothic UI", 15, "bold")).pack(anchor="w")
        ttk.Label(root, text="受信専用：CI-Vは読み取りコマンドのみ / CW送信・PTT操作なし。コンテスト設定は不要です。",
                  foreground="#266343").pack(anchor="w", pady=(0, 7))
        rig = ttk.LabelFrame(root, text="無線機接続（USB Serial Port A）", padding=8)
        rig.pack(fill="x", pady=(5, 0))
        row = ttk.Frame(rig); row.pack(fill="x")
        ttk.Label(row, text="COM").pack(side="left")
        self.com_box = ttk.Combobox(row, textvariable=self.port, width=33)
        self.com_box.pack(side="left", padx=5)
        ttk.Button(row, text="ポート検索", command=self.refresh_ports).pack(side="left")
        ttk.Label(row, text="速度").pack(side="left", padx=(12, 3))
        ttk.Combobox(row, textvariable=self.baud, width=9, state="readonly",
                     values=("9600", "19200", "38400", "57600", "115200")).pack(side="left")
        ttk.Label(row, text="CI-Vアドレス").pack(side="left", padx=(12, 3))
        ttk.Entry(row, textvariable=self.address, width=5).pack(side="left")
        row2 = ttk.Frame(rig); row2.pack(fill="x", pady=(7, 2))
        ttk.Button(row2, text="IC-705確認・情報取得", command=self.connect).pack(side="left")
        ttk.Button(row2, text="切断", command=self.disconnect).pack(side="left", padx=8)
        ttk.Button(row2, text="無線機CWピッチを受信トーンに設定", command=self.use_pitch).pack(side="left")
        ttk.Label(rig, textvariable=self.radio_info, wraplength=810).pack(anchor="w", pady=(5, 0))
        ttk.Label(rig, textvariable=self.radio_extra, wraplength=810).pack(anchor="w", pady=(3, 0))
        sound = ttk.LabelFrame(root, text="CW音声・録音（Windows録音入力、USB AF）", padding=8)
        sound.pack(fill="x", pady=(8, 0))
        audio_row = ttk.Frame(sound); audio_row.pack(fill="x")
        ttk.Label(audio_row, text="入力").pack(side="left")
        self.audio_box = ttk.Combobox(audio_row, textvariable=self.audio_device, width=50)
        self.audio_box.pack(side="left", padx=5, fill="x", expand=True)
        ttk.Button(audio_row, text="音声デバイス検索", command=self.refresh_audio).pack(side="left")
        control = ttk.Frame(sound); control.pack(fill="x", pady=(7, 0))
        ttk.Label(control, text="受信トーン Hz").pack(side="left")
        ttk.Entry(control, textvariable=self.tone, width=7).pack(side="left", padx=6)
        ttk.Button(control, text="ライブCW復号開始", command=self.start_audio).pack(side="left", padx=5)
        ttk.Button(control, text="停止", command=self.stop_audio).pack(side="left", padx=4)
        ttk.Label(control, text="WAV録音秒数").pack(side="left", padx=(12, 4))
        ttk.Combobox(control, textvariable=self.record_seconds, values=("10", "20", "30", "60"),
                     state="readonly", width=4).pack(side="left")
        ttk.Button(control, text="録音→復号→保存", command=self.record_wav).pack(side="left", padx=5)
        ttk.Label(sound, textvariable=self.audio_info, wraplength=800).pack(anchor="w", pady=(6, 2))
        ttk.Label(sound, text="ライブは実験用Goertzel単一トーン復号（8秒窓/4秒更新）。WAVは16kHzモノラルPCMで保存し、DeepCW再評価にも使用できます。",
                  wraplength=790, foreground="#5b6066").pack(anchor="w")
        textframe = ttk.LabelFrame(root, text="受信結果・診断イベント（QSO自動登録なし）", padding=8)
        textframe.pack(fill="both", expand=True, pady=(8, 0))
        scroller = ttk.Scrollbar(textframe)
        scroller.pack(side="right", fill="y")
        self.text = tk.Text(textframe, height=18, state="disabled", wrap="word", yscrollcommand=scroller.set)
        self.text.pack(fill="both", expand=True)
        scroller.config(command=self.text.yview)
        ttk.Label(root, text=f"診断ログ: {self.trace_path}", wraplength=810, foreground="#5b6066").pack(anchor="w", pady=(7, 0))
        ttk.Label(root, text="IC-705ではUSB AF/IF出力をAFへ設定。Windows側は『IC-705 Serial Port A (CI-V)』と録音用USB Audio入力を別々に指定。",
                  foreground="#5b6066", wraplength=810).pack(anchor="w", pady=(3, 0))

    def _record(self, event: str, **fields) -> None:
        if self.trace.closed:
            return
        self.trace.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                                     "event": event, **fields}, ensure_ascii=False) + "\n")
        self.trace.flush()

    def _append(self, line: str) -> None:
        if self._closing:
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        self.text.configure(state="normal")
        self.text.insert("end", f"[{stamp}] {line}\n")
        if int(self.text.index("end-1c").split(".")[0]) > 500:
            self.text.delete("1.0", "80.0")
        self.text.see("end")
        self.text.configure(state="disabled")

    def refresh_ports(self):
        try:
            found = com_port_options()
            self.ports = {f"{port} : {desc}": port for port, desc in found}
            self.com_box.configure(values=list(self.ports))
            wanted = choose_port_a(found)
            if wanted and not self.port.get().strip():
                self.port.set(next(k for k, v in self.ports.items() if v == wanted))
            self._append(f"COM検索 {len(found)}件。CI-VはSerial Port A、Port Bを誤選択しないでください")
            self._record("ports", found=[{"port": p, "description": d} for p, d in found])
        except Exception as exc:
            self._append(f"COM列挙失敗：{exc}")

    def refresh_audio(self):
        try:
            devices = list_devices()
            self.audio_devices = {f"{i}: {name}": i for i, name, _ in devices}
            self.audio_box.configure(values=list(self.audio_devices))
            hints = [k for k in self.audio_devices if "USB" in k.upper() or "IC-705" in k.upper()]
            if len(hints) == 1 and not self.audio_device.get():
                self.audio_device.set(hints[0])
            self._append(f"Windows録音入力：{len(devices)}件。USB Audioを選択してください")
            self._record("audio_devices", found=[{"index": i, "name": n} for i, n, _ in devices])
        except Exception as exc:
            self._append(f"音声デバイス列挙失敗：{exc}")

    def _selected_port(self) -> str:
        value = self.port.get().strip()
        port = self.ports.get(value, value.split(" ", 1)[0].upper())
        if not port.startswith("COM") or not port[3:].isdigit():
            raise ValueError("CI-V Port AのCOM番号を指定してください")
        for description, identified in self.ports.items():
            if identified == port and "IC-705" in description.upper() and "PORT B" in description.upper():
                raise ValueError("Serial Port Bを選択しています。Port A (CI-V)を選び直してください")
        return port

    def _selected_audio(self) -> int:
        value = self.audio_device.get().strip()
        if value in self.audio_devices:
            return self.audio_devices[value]
        prefix = value.split(":", 1)[0]
        if not prefix.isdigit():
            raise ValueError("録音デバイスを一覧から選択してください")
        return int(prefix)

    def _tone(self) -> int:
        val = int(self.tone.get())
        if not 400 <= val <= 1100:
            raise ValueError("CWトーンは400～1100Hzで指定してください")
        return val

    def connect(self):
        try:
            port, baud = self._selected_port(), int(self.baud.get())
            addr = int(self.address.get().strip().upper().removeprefix("0X"), 16)
            monitor = IC705ProbeMonitor(port, Queue(), baud=baud, address=addr)
        except (ValueError, TypeError) as exc:
            messagebox.showerror("IC-705接続", str(exc), parent=self.window)
            return
        self.disconnect()
        self.radio_events = monitor.events
        self.radio = monitor
        self.radio_info.set(f"{port} 確認中。19 00がA4hを返す必要があります")
        self._record("radio_connect", port=port, baud=baud, address=f"{addr:02X}")
        monitor.start()

    def disconnect(self):
        if self.radio is not None:
            self.radio.stop()
            self.radio = None
        self.last_snapshot = None
        self.radio_info.set("CI-V切断（または停止中）")

    def use_pitch(self):
        if self.last_snapshot is None or self.last_snapshot.cw_pitch_approx_hz is None:
            self._append("CWピッチが取得できていません。受信トーンを手動指定してください")
            return
        value = self.last_snapshot.cw_pitch_approx_hz
        self.tone.set(str(value))
        self._append(f"CWトーンを約{value}Hzに設定（IC-705ピッチ取得値の換算参考）")

    def start_audio(self):
        try:
            if self.recording:
                raise ValueError("WAV録音中はライブ受信を開始できません")
            device, tone = self._selected_audio(), self._tone()
            monitor = AudioDecodeMonitor(device, tone, Queue())
        except (ValueError, TypeError) as exc:
            messagebox.showerror("CW受信", str(exc), parent=self.window)
            return
        self.stop_audio()
        self.audio_events = monitor.events
        self.audio = monitor
        self.audio_info.set("USB音声受信中。最初の復号候補は約8秒以降（機械的復号・未確定）")
        self._record("audio_start", device=device, tone_hz=tone, sample_rate=16000)
        monitor.start()

    def stop_audio(self):
        if self.audio is not None:
            self.audio.stop()
            self.audio = None
        self.audio_info.set("CWライブ受信停止（送信禁止）")

    def record_wav(self):
        try:
            if self.recording:
                raise ValueError("すでにWAV録音中です")
            device, tone = self._selected_audio(), self._tone()
            seconds = int(self.record_seconds.get())
            if seconds not in (10, 20, 30, 60):
                raise ValueError("録音時間は10/20/30/60秒です")
        except (ValueError, TypeError) as exc:
            messagebox.showerror("WAV録音", str(exc), parent=self.window)
            return
        self.stop_audio()
        self.recording = True
        path = self.base / ("ic705_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".wav")
        self.audio_info.set(f"{seconds}秒録音中：CWを受信してください（送信なし）")
        self._record("wav_start", device=device, tone_hz=tone, seconds=seconds, file=path.name)
        def worker():
            try:
                try:
                    capture_wav(str(path), device=device, seconds=seconds, sample_rate=16000)
                except Exception as first:
                    # PortAudio / Windows reports PaErrorCode -9997 for unsupported samplerate.
                    if not ("sample rate" in str(first).lower() or "-9997" in str(first)):
                        raise
                    temp48 = path.with_name(path.stem + "_temporary_48k.wav")
                    try:
                        capture_wav(str(temp48), device=device, seconds=seconds, sample_rate=48000)
                        convert_wav_48k_to_16k(str(temp48), str(path))
                    finally:
                        temp48.unlink(missing_ok=True)
                decoded = decode_file(path, tone)
                self.record_events.put(("done", str(path), decoded.text))
            except Exception as exc:
                self.record_events.put(("error", str(path), str(exc)))
        Thread(target=worker, daemon=True, name="IC705-WAV-RX").start()

    def _poll(self):
        if self._closing:
            return
        try:
            while True:
                e = self.radio_events.get_nowait()
                if e.kind == "identified":
                    self._append(e.message)
                    self._record("radio_identified", message=e.message)
                elif e.kind == "snapshot" and e.snapshot is not None:
                    s = e.snapshot
                    self.last_snapshot = s
                    self.radio_info.set(f"IC-705  {s.frequency_hz/1_000_000:.6f} MHz / {s.mode} / CI-V受信専用")
                    self.radio_extra.set(
                        f"Sメーター raw={s.s_meter_raw if s.s_meter_raw is not None else '--'} "
                        f"(120≈S9) / CWピッチ ≈{s.cw_pitch_approx_hz or '--'} Hz / "
                        f"キー速度 ≈{s.key_speed_approx_wpm or '--'} WPM / "
                        f"RF設定 raw={s.rf_setting_raw if s.rf_setting_raw is not None else '--'} "
                        f"(W換算不可) / BK-IN={s.break_in} / TX={s.tx_status}")
                    self._record("civ_snapshot", **asdict(s))
                    if s.warnings:
                        self._append("一部のCI-V項目を取得できません: " + "; ".join(s.warnings))
                elif e.kind == "error":
                    self.radio_info.set("CI-V停止: " + e.message)
                    self._append("CI-Vエラー: " + e.message)
                    self._record("civ_error", message=e.message)
        except Empty:
            pass
        try:
            while True:
                item = self.audio_events.get_nowait()
                if item.event == "audio_level" and item.level_dbfs is not None:
                    self.audio_info.set(f"USB音声レベル {item.level_dbfs:.1f} dBFS / 単一トーンCW復号中（送信なし）")
                    self._record("audio_level", dbfs=item.level_dbfs)
                    continue
                if item.error:
                    self._append("音声: " + item.error)
                    self._record("audio_error", detail=item.error)
                elif item.text:
                    self._append(f"CW候補 [{item.wpm or '--'} WPM]: {item.text}")
                    self._record("cw_candidate", text=item.text, wpm=item.wpm, origin=item.origin)
        except Empty:
            pass
        try:
            while True:
                kind, path, detail = self.record_events.get_nowait()
                self.recording = False
                if kind == "done":
                    self.audio_info.set(f"WAV保存済み: {path}")
                    self._append(f"録音WAV保存: {path}")
                    self._append(f"録音の実験復号: {detail or '文字検出なし'}")
                    self._record("wav_complete", file=path, cw_candidate=detail)
                else:
                    self.audio_info.set("WAV録音失敗: " + detail)
                    self._append("WAV録音失敗: " + detail)
                    self._record("wav_error", file=path, message=detail)
        except Empty:
            pass
        self.window.after(200, self._poll)

    def close(self):
        if self._closing:
            return
        self._closing = True
        self.disconnect()
        self.stop_audio()
        self._record("session_end", wav_recording_may_continue=self.recording)
        self.trace.close()
        self.window.destroy()
