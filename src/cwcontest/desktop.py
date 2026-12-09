"""Windows-first two-window GUI. All RF transmission is intentionally disabled."""
from __future__ import annotations

from datetime import datetime
import json
import os
import sqlite3
from queue import Empty, Queue
from threading import Thread
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .core import ALLOWED_BANDS, JST, LogValidationError, QSO
from .contest_number import generate_sent_nr, DEFAULT_CW_RST, format_sent_exchange
from .desktop_data import DesktopSettings, DesktopStorage, summarize_live_log, manual_radio_state, MANUAL_RADIO_MODEL, ExternalExportAfterCommit
from .contest_radio import RadioState
from .radio_monitor import RadioMonitor, RadioUpdate
from .icom_models import MODELS, BY_NAME
from .receive_monitor import AudioDecodeMonitor, CandidateTracker, ReceiveUpdate, decode_file
from .candidate_selection import evaluate_candidates
from .usb_pilot import usb_pilot_settings, usb_pilot_models, is_usb_pilot_settings
from .pilot_engine import simulate_qso, simulate_sp_qso, PilotRejected
from .deepcw_live import DeepCWLiveClient, DeepCWLiveConfig
from .sp_live import SPLiveCoordinator
from .rx_diagnostics import RxTrace, replay_sp_wav

CONTEST_LABELS = {"ALL_JA": "ALL JA", "ACAG": "全市全郡"}
LABEL_TO_CONTEST = {v: k for k, v in CONTEST_LABELS.items()}


class DesktopApp:
    def __init__(self, root: tk.Tk, storage: DesktopStorage | None = None):
        self.root = root
        self.storage = storage or DesktopStorage()
        self.settings: DesktopSettings | None = None
        self.log_window: tk.Toplevel | None = None
        self.tree: ttk.Treeview | None = None
        self.log_summary_var = tk.StringVar(value="ログ待機中")
        self.notice_var = tk.StringVar(value="送信禁止 / 単一トーン受信は実験版。QSOは手動確定のみ")
        self._log_stamp: tuple | None = None
        self._closing = False
        self._pending_afters: set[str] = set()
        self.radio_state: RadioState | None = None
        self._manual_confirmed = False  # explicitly per-session, never persisted
        self.radio_monitor: RadioMonitor | None = None
        self.radio_events: Queue[RadioUpdate] = Queue()
        self.selected_station: str | None = None  # stale candidates invalidated on band changes
        self.candidate_tracker = CandidateTracker()
        self.rx_monitor: AudioDecodeMonitor | None = None
        self.deepcw_live: DeepCWLiveClient | None = None
        self.sp_live: SPLiveCoordinator | None = None
        self.rx_trace: RxTrace | None = None
        self.replay_thread: Thread | None = None
        self.replay_results: Queue[tuple[str, object]] = Queue()
        self.replay_times_var = tk.StringVar(value="")
        self.diagnostics_var = tk.StringVar(value="DeepCW診断ログ：未開始")
        self.sp_live_var = tk.StringVar(value="DeepCWライブ：停止（送信禁止）")
        self.deepcw_python_var = tk.StringVar(value="")
        self.deepcw_decoder_var = tk.StringVar(value="")
        self.deepcw_model_var = tk.StringVar(value="")
        self.deepcw_metadata_var = tk.StringVar(value="")
        self.rx_events: Queue[ReceiveUpdate] = Queue()
        self.rx_var = tk.StringVar(value="PC CW受信停止中（送信禁止）")
        self.rx_text_var = tk.StringVar(value="最後の復号: --")
        self.audio_device_var = tk.StringVar(value="")
        self.audio_tone_var = tk.StringVar(value="700")
        self.candidate_tree: ttk.Treeview | None = None
        self._audio_devices: dict[str, int] = {}
        self.radio_var = tk.StringVar(value="CI-V未接続（受信状態不明）")
        self.worked_var = tk.StringVar(value="交信済み局判定: コンテスト期間未設定")
        self.civ_var = tk.StringVar()
        self.radio_model_var = tk.StringVar(value="IC-7300")
        self.civ_transport_var = tk.StringVar(value="USB")
        self.address_override_var = tk.StringVar()
        self.radio_state_source_var = tk.StringVar(value="CIV")
        self.manual_frequency_var = tk.StringVar()
        self.manual_mode_var = tk.StringVar(value="CW")
        self.audio_source_var = tk.StringVar(value="USB_AUDIO")
        self.keying_source_var = tk.StringVar(value="CIV")
        self.keying_port_var = tk.StringVar()
        self.external_logger_var = tk.StringVar(value="NONE")
        self.external_log_var = tk.StringVar(value="外部ロギング: 未設定（内部SQLiteへ記録）")
        self.radio_ident_var = tk.StringVar(value="無線機未確認（送信禁止）")
        self.usb_pilot_var = tk.StringVar(value="USB直結パイロット：IC-7300を基準（送信無効）")
        self.operation_mode_var = tk.StringVar(value="RUN")
        self.verified_radio_model: str | None = None
        self.start_var = tk.StringVar()
        self.end_var = tk.StringVar()
        self.call_var = tk.StringVar()
        self.contest_var = tk.StringVar(value=CONTEST_LABELS["ALL_JA"])
        self.nr_var = tk.StringVar()
        self.place_code_var = tk.StringVar()
        self.power_w_var = tk.StringVar()
        self.area_override_var = tk.StringVar()
        self.nr_generation_var = tk.StringVar(value="運用地・送信出力(W)を入力すると送信NRを自動生成します。")
        self.band_var = tk.StringVar(value="7")
        self.other_call_var = tk.StringVar()
        self.other_nr_var = tk.StringVar()
        self.other_rst_var = tk.StringVar(value=DEFAULT_CW_RST)
        self._configure_root()
        self._create_settings_ui()
        self._load_deepcw_paths()
        try:
            loaded = self.storage.load_settings()
            # An empty form is intentional for new users; it must not invent a callsign.
            if loaded.station_callsign:
                self.settings = loaded
                self.call_var.set(loaded.station_callsign)
                self.contest_var.set(CONTEST_LABELS[loaded.contest_id])
                self.nr_var.set(loaded.sent_nr)
                self.place_code_var.set(loaded.operation_place_code)
                self.power_w_var.set(loaded.transmit_power_w)
                self.area_override_var.set(loaded.all_ja_area_override)
                self.band_var.set(loaded.band)
                self.start_var.set(loaded.contest_start_jst)
                self.end_var.set(loaded.contest_end_jst)
                self.civ_var.set(loaded.civ_port)
                self.radio_model_var.set(loaded.radio_model)
                self.civ_transport_var.set(loaded.civ_transport)
                self.address_override_var.set(loaded.civ_address_override)
                self.radio_state_source_var.set(loaded.radio_state_source)
                self.manual_frequency_var.set(loaded.manual_frequency_mhz)
                self.manual_mode_var.set(loaded.manual_cw_mode)
                self.audio_source_var.set(loaded.audio_source)
                self.keying_source_var.set(loaded.keying_source)
                self.keying_port_var.set(loaded.keying_port)
                self.external_logger_var.set(loaded.external_logger)
                self.operation_mode_var.set(loaded.operation_mode)
                self.audio_tone_var.set(str(loaded.cw_tone_hz))
                self.audio_device_var.set(str(loaded.audio_device) if loaded.audio_device >= 0 else "")
        except LogValidationError as exc:
            messagebox.showwarning("設定読み込み", str(exc), parent=self.root)
        self._refresh_band_choices()
        self._auto_update_nr()
        for variable in (self.place_code_var, self.power_w_var, self.area_override_var,
                         self.contest_var, self.band_var):
            variable.trace_add("write", self._on_nr_inputs_changed)
        self._show_export_status()
        self._update_transport_buttons()
        self._update_source_controls()
        self._update_usb_pilot_status()
        # A manual frequency is only valid after an explicit click this session.
        for variable in (self.manual_frequency_var, self.manual_mode_var, self.band_var):
            variable.trace_add("write", self._invalidate_manual_on_edit)
        self.open_log_window()
        self._schedule_poll(1000, self._poll_log)
        self._schedule_poll(200, self._poll_radio_events)
        self._schedule_poll(300, self._poll_rx_events)
        self._schedule_poll(350, self._poll_replay_results)

    def _schedule_poll(self, delay_ms: int, callback):
        if self._closing:
            return
        holder = [""]
        def invoke():
            self._pending_afters.discard(holder[0])
            if not self._closing:
                callback()
        holder[0] = self.root.after(delay_ms, invoke)
        self._pending_afters.add(holder[0])

    def _configure_root(self):
        self.root.title("ICOM CWコンテスト - 設定")
        self.root.geometry("720x1000+45+45")
        self.root.minsize(640, 880)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        try:
            ttk.Style(self.root).theme_use("vista" if os.name == "nt" else "clam")
        except tk.TclError:
            pass

    def _create_settings_ui(self):
        viewport = ttk.Frame(self.root)
        viewport.pack(fill="both", expand=True)
        self.form_canvas = tk.Canvas(viewport, borderwidth=0, highlightthickness=0)
        self.form_scrollbar = ttk.Scrollbar(viewport, orient="vertical", command=self.form_canvas.yview)
        self.form_canvas.configure(yscrollcommand=self.form_scrollbar.set)
        self.form_scrollbar.pack(side="right", fill="y")
        self.form_canvas.pack(side="left", fill="both", expand=True)
        wrapper = ttk.Frame(self.form_canvas, padding=16)
        canvas_window = self.form_canvas.create_window((0, 0), window=wrapper, anchor="nw")
        wrapper.bind("<Configure>", lambda _e: self.form_canvas.configure(
            scrollregion=self.form_canvas.bbox("all")))
        self.form_canvas.bind("<Configure>", lambda e: self.form_canvas.itemconfigure(
            canvas_window, width=e.width))
        self.root.bind("<MouseWheel>", self._on_mousewheel)
        self.root.bind("<Button-4>", lambda _e: self.form_canvas.yview_scroll(-1, "units"))
        self.root.bind("<Button-5>", lambda _e: self.form_canvas.yview_scroll(1, "units"))
        ttk.Label(wrapper, text="ICOM / CWコンテスト", font=("Yu Gothic UI" if os.name == "nt" else "TkDefaultFont", 15, "bold")).pack(anchor="w")
        ttk.Label(wrapper, text="自局設定（設定値は次回起動時も保持）").pack(anchor="w", pady=(3, 10))
        pilot = ttk.LabelFrame(wrapper, text="USB直結パイロット（ハードウェア開発は保留）", padding=9)
        pilot.pack(fill="x", pady=(0, 10))
        ttk.Button(pilot, text="USB直結設定を適用", command=self._apply_usb_pilot).pack(anchor="w")
        operating = ttk.Frame(pilot)
        operating.pack(fill="x", pady=(7, 0))
        ttk.Label(operating, text="コンテスト運用").pack(side="left", padx=(0, 8))
        ttk.Radiobutton(operating, text="RUN（自局がCQを出す）", variable=self.operation_mode_var,
                        value="RUN").pack(side="left")
        ttk.Radiobutton(operating, text="S&P（相手局のCQへ応答）", variable=self.operation_mode_var,
                        value="S_AND_P").pack(side="left", padx=(14, 0))
        ttk.Button(pilot, text="模擬QSOを試す（無線機へ送信しない）",
                   command=self._open_pilot_simulation).pack(anchor="w", pady=(6, 0))
        ttk.Label(pilot, textvariable=self.usb_pilot_var, wraplength=560).pack(anchor="w", pady=(5, 0))
        ttk.Label(pilot, text="USB Audio + USB CI-V + CW 17h（送信タイミングは無線機内蔵キーヤー）。実機RF送信は未検証・無効。",
                  foreground="#505c6b", wraplength=560).pack(anchor="w", pady=(3, 0))
        form = ttk.LabelFrame(wrapper, text="送信局・コンテスト情報", padding=12)
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        for i, title in enumerate(("自局コールサイン", "コンテスト", "手動バンド (MHz)",
                                    "運用地（JCC/JCG/区番号）", "送信出力（W）", "ALL JA地域番号（北海道等）",
                                    "送信ナンバー（RST不要）", "開催開始 (JST)", "開催終了 (JST)")):
            ttk.Label(form, text=title).grid(row=i, column=0, sticky="w", padx=(0, 12), pady=5)
        ttk.Entry(form, textvariable=self.call_var).grid(row=0, column=1, sticky="ew", pady=5)
        self.contest_box = ttk.Combobox(form, textvariable=self.contest_var, state="readonly", values=list(LABEL_TO_CONTEST))
        self.contest_box.grid(row=1, column=1, sticky="ew", pady=5)
        self.contest_box.bind("<<ComboboxSelected>>", lambda event: self._refresh_band_choices())
        self.band_box = ttk.Combobox(form, textvariable=self.band_var, state="readonly")
        self.band_box.grid(row=2, column=1, sticky="ew", pady=5)
        ttk.Entry(form, textvariable=self.place_code_var).grid(row=3, column=1, sticky="ew", pady=5)
        ttk.Entry(form, textvariable=self.power_w_var).grid(row=4, column=1, sticky="ew", pady=5)
        ttk.Entry(form, textvariable=self.area_override_var).grid(row=5, column=1, sticky="ew", pady=5)
        self.nr_entry = ttk.Entry(form, textvariable=self.nr_var)
        self.nr_entry.grid(row=6, column=1, sticky="ew", pady=5)
        ttk.Entry(form, textvariable=self.start_var).grid(row=7, column=1, sticky="ew", pady=5)
        ttk.Entry(form, textvariable=self.end_var).grid(row=8, column=1, sticky="ew", pady=5)
        ttk.Label(form, text="送信RST：599（CW定型・固定。5NNは受信時の略記として認識）",
                  foreground="#28633e").grid(row=12, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(form, textvariable=self.nr_generation_var, foreground="#505c6b", wraplength=530).grid(
            row=9, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(form, text="運用地例: 平塚1104 / 三浦郡11007 / 横浜市金沢区110108。番号の実在・現存は未照合。",
                  foreground="#505c6b", wraplength=550).grid(row=10, column=0, columnspan=2, sticky="w", pady=(3, 0))
        ttk.Label(form, text="ALL JAは都府県・北海道地域番号、全市全郡は市郡区番号。出力は交信時の実際のW数。",
                  foreground="#505c6b", wraplength=550).grid(row=11, column=0, columnspan=2, sticky="w", pady=(3, 0))
        radio_frame = ttk.LabelFrame(wrapper, text="ICOM CI-V 接続（無線機確認は19 00 / 送信禁止）", padding=9)
        radio_frame.pack(fill="x", pady=(12, 0))
        model_line = ttk.Frame(radio_frame)
        model_line.pack(fill="x")
        ttk.Label(model_line, text="想定無線機").pack(side="left", padx=(0, 8))
        self.radio_model_box = ttk.Combobox(model_line, textvariable=self.radio_model_var,
                                            state="readonly", width=22,
                                            values=[x.name for x in MODELS] + [MANUAL_RADIO_MODEL])
        self.radio_model_box.pack(side="left")
        self.radio_model_box.bind("<<ComboboxSelected>>", self._on_radio_model_change)
        ttk.Label(model_line, text="アドレス変更時").pack(side="left", padx=(12, 5))
        ttk.Entry(model_line, textvariable=self.address_override_var, width=5).pack(side="left")
        transport_line = ttk.Frame(radio_frame)
        transport_line.pack(fill="x", pady=(6, 0))
        ttk.Label(transport_line, text="接続方式").pack(side="left", padx=(0, 8))
        ttk.Radiobutton(transport_line, text="USB", variable=self.civ_transport_var,
                        value="USB").pack(side="left")
        self.bt_button = ttk.Radiobutton(transport_line, text="Bluetooth SPP", variable=self.civ_transport_var,
                                         value="Bluetooth")
        self.bt_button.pack(side="left", padx=(14, 0))
        ttk.Label(transport_line, text="Wi-Fiは標準対象外", foreground="#505c6b").pack(side="left", padx=(15, 0))
        line = ttk.Frame(radio_frame)
        line.pack(fill="x", pady=(7, 0))
        ttk.Label(line, text="COMポート").pack(side="left", padx=(0, 7))
        ttk.Entry(line, textvariable=self.civ_var, width=11).pack(side="left", padx=(0, 9))
        self.radio_connect_button = ttk.Button(line, text="無線機確認", command=self._connect_radio)
        self.radio_connect_button.pack(side="left")
        ttk.Button(line, text="切断", command=self._disconnect_radio).pack(side="left", padx=(8, 0))
        ttk.Button(line, text="IC-705受信実機検証", command=self._open_ic705_receive_pilot).pack(side="left", padx=(9, 0))
        ttk.Button(radio_frame, text="仮想コンテスト試験（RF禁止）", command=self._open_virtual_contest).pack(anchor="w", pady=(7, 0))
        ttk.Label(radio_frame, textvariable=self.radio_ident_var).pack(anchor="w", pady=(7, 2))
        ttk.Label(radio_frame, textvariable=self.radio_var).pack(anchor="w", pady=(2, 3))
        ttk.Label(radio_frame, textvariable=self.worked_var).pack(anchor="w")
        source = ttk.LabelFrame(wrapper, text="周波数・モードの情報源", padding=9)
        source.pack(fill="x", pady=(10, 0))
        source_line = ttk.Frame(source)
        source_line.pack(fill="x")
        ttk.Radiobutton(source_line, text="CI-V自動取得", variable=self.radio_state_source_var,
                        value="CIV", command=self._on_radio_source_change).pack(side="left")
        ttk.Radiobutton(source_line, text="手動固定（CI-V不要）", variable=self.radio_state_source_var,
                        value="MANUAL", command=self._on_radio_source_change).pack(side="left", padx=(12, 0))
        manual_line = ttk.Frame(source)
        manual_line.pack(fill="x", pady=(6, 0))
        ttk.Label(manual_line, text="周波数 MHz").pack(side="left")
        self.manual_freq_entry = ttk.Entry(manual_line, textvariable=self.manual_frequency_var, width=13)
        self.manual_freq_entry.pack(side="left", padx=(6, 12))
        ttk.Label(manual_line, text="モード").pack(side="left")
        self.manual_mode_combo = ttk.Combobox(manual_line, textvariable=self.manual_mode_var,
                                               state="readonly", values=("CW", "CW-R"), width=7)
        self.manual_mode_combo.pack(side="left", padx=(6, 12))
        self.manual_confirm_button = ttk.Button(manual_line, text="手動周波数確定", command=self._confirm_manual_frequency)
        self.manual_confirm_button.pack(side="left")
        ttk.Label(source, text="手動固定は実機の周波数を検証しません。起動・変更のたびに再確定が必要です。",
                  foreground="#505c6b").pack(anchor="w", pady=(5, 0))
        audio = ttk.LabelFrame(wrapper, text="CW受信音声（USB Audio / ヘッドホン → LINE IN）", padding=9)
        audio.pack(fill="x", pady=(12, 0))
        audio_source_line = ttk.Frame(audio)
        audio_source_line.pack(fill="x", pady=(0, 5))
        ttk.Radiobutton(audio_source_line, text="USB Audio", variable=self.audio_source_var,
                        value="USB_AUDIO").pack(side="left")
        ttk.Radiobutton(audio_source_line, text="アナログAF→PC入力", variable=self.audio_source_var,
                        value="ANALOG_AF").pack(side="left", padx=(12, 0))
        audio_line = ttk.Frame(audio)
        audio_line.pack(fill="x")
        ttk.Label(audio_line, text="入力デバイス").pack(side="left")
        self.audio_box = ttk.Combobox(audio_line, textvariable=self.audio_device_var, width=28)
        self.audio_box.pack(side="left", fill="x", expand=True, padx=(5, 6))
        ttk.Button(audio_line, text="一覧取得", command=self._refresh_audio_devices).pack(side="left")
        tone_line = ttk.Frame(audio)
        tone_line.pack(fill="x", pady=(7, 0))
        ttk.Label(tone_line, text="CW音程(Hz)").pack(side="left")
        ttk.Entry(tone_line, textvariable=self.audio_tone_var, width=7).pack(side="left", padx=(5, 12))
        ttk.Button(tone_line, text="受信開始", command=self._start_rx).pack(side="left")
        ttk.Button(tone_line, text="停止", command=self._stop_rx).pack(side="left", padx=(6, 0))
        ttk.Button(tone_line, text="WAV試験", command=self._open_rx_wav).pack(side="left", padx=(6, 0))
        ttk.Label(audio, textvariable=self.rx_var).pack(anchor="w", pady=(6, 0))
        ttk.Label(audio, textvariable=self.rx_text_var, wraplength=560).pack(anchor="w", pady=(4, 0))
        deepcw_box = ttk.LabelFrame(wrapper, text="DeepCWライブ / S&P受信試験（外部モデル・RF送信禁止）", padding=9)
        deepcw_box.pack(fill="x", pady=(10, 0))
        for title, variable, label, filetypes in (
            ("Python実行ファイル", self.deepcw_python_var, "Python実行ファイル", [("実行ファイル", "*.exe"), ("すべて", "*")]),
            ("DeepCW公式Python例", self.deepcw_decoder_var, "decode_morse.py", [("Python", "*.py")]),
            ("ONNXモデル", self.deepcw_model_var, "model.onnx", [("ONNX", "*.onnx")]),
            ("モデルメタデータ", self.deepcw_metadata_var, "model.onnx.json", [("JSON", "*.json")]),
        ):
            line = ttk.Frame(deepcw_box)
            line.pack(fill="x", pady=1)
            ttk.Label(line, text=title, width=19).pack(side="left")
            ttk.Entry(line, textvariable=variable, width=34).pack(side="left", fill="x", expand=True)
            ttk.Button(line, text="選択", command=lambda v=variable, t=label, ft=filetypes: self._browse_deepcw(v,t,ft)).pack(side="left")
        deepcw_buttons = ttk.Frame(deepcw_box)
        deepcw_buttons.pack(fill="x", pady=(5, 0))
        ttk.Button(deepcw_buttons, text="DeepCWライブ受信開始", command=self._start_deepcw_live).pack(side="left")
        ttk.Button(deepcw_buttons, text="DeepCW停止", command=self._stop_deepcw_live).pack(side="left", padx=(5, 0))
        ttk.Button(deepcw_buttons, text="S&P模擬送信を進める", command=self._simulate_sp_tx).pack(side="left", padx=(5, 0))
        replay_line = ttk.Frame(deepcw_box)
        replay_line.pack(fill="x", pady=(6, 0))
        ttk.Button(replay_line, text="録音WAVをリプレイ検証", command=self._start_sp_wav_replay).pack(side="left")
        ttk.Label(replay_line, text="模擬送信ボタンの時刻(秒・任意)").pack(side="left", padx=(10, 3))
        ttk.Entry(replay_line, textvariable=self.replay_times_var, width=16).pack(side="left")
        ttk.Label(deepcw_box, textvariable=self.diagnostics_var, wraplength=565).pack(anchor="w", pady=(4, 0))
        ttk.Label(deepcw_box, textvariable=self.sp_live_var, wraplength=565).pack(anchor="w", pady=(6, 0))
        ttk.Label(deepcw_box, text="モデルは同梱しません。Python環境にNumPy・ONNX Runtimeが必要。ライブ処理は受信専用でログも保存しません。",
                  foreground="#505c6b", wraplength=565).pack(anchor="w", pady=(4, 0))
        keying = ttk.LabelFrame(wrapper, text="CWキーイング設定（現在は送信機能無効）", padding=9)
        keying.pack(fill="x", pady=(10, 0))
        keying_line = ttk.Frame(keying)
        keying_line.pack(fill="x")
        self.keying_civ_button = ttk.Radiobutton(keying_line, text="CI-V CW 17h", variable=self.keying_source_var,
                                                 value="CIV")
        self.keying_civ_button.pack(side="left")
        ttk.Radiobutton(keying_line, text="USB KEY（外付け）", variable=self.keying_source_var,
                        value="USB_KEY").pack(side="left", padx=(12, 0))
        ttk.Label(keying_line, text="KEY側COM").pack(side="left", padx=(12, 5))
        ttk.Entry(keying_line, textvariable=self.keying_port_var, width=9).pack(side="left")
        ttk.Label(keying, text="出力回路/プロトコル未確定のためKEY操作は行いません。設定のみ保存します。",
                  foreground="#8a4b00").pack(anchor="w", pady=(4, 0))
        logger_frame = ttk.LabelFrame(wrapper, text="既存ロギングソフト連携（取込みファイルを自動更新）", padding=9)
        logger_frame.pack(fill="x", pady=(10, 0))
        logger_modes = ttk.Frame(logger_frame)
        logger_modes.pack(fill="x")
        for name, label in (("NONE", "内部のみ"), ("CTESTWIN", "CTESTWIN"), ("ZLOG", "zLog令和版")):
            ttk.Radiobutton(logger_modes, text=label, variable=self.external_logger_var,
                            value=name).pack(side="left", padx=(0, 15))
        ttk.Label(logger_frame, text="CTESTWIN: TXT形式 / zLog: ADIF形式。相手ソフトへの取込み操作は別途必要です。",
                  foreground="#505c6b", wraplength=565).pack(anchor="w", pady=(4, 0))
        ttk.Label(logger_frame, textvariable=self.external_log_var,
                  foreground="#505c6b", wraplength=560).pack(anchor="w", pady=(4, 0))
        buttons = ttk.Frame(wrapper)
        buttons.pack(fill="x", pady=(14, 8))
        ttk.Button(buttons, text="設定を保存", command=self._on_save).pack(side="left", padx=(0, 10))
        ttk.Button(buttons, text="交信ログを表示", command=self.open_log_window).pack(side="left")
        ttk.Label(wrapper, textvariable=self.notice_var, foreground="#8a4b00", wraplength=520).pack(anchor="w", pady=(12, 3))
        ttk.Label(wrapper, text="本GUIは受信・候補提示・手動ログ登録まで。USB KEY出力・自動送信は未実装。", foreground="#505c6b").pack(anchor="w")

    def _on_mousewheel(self, event):
        if not self._closing and event.delta:
            self.form_canvas.yview_scroll(-int(event.delta / 120) or (-1 if event.delta > 0 else 1), "units")

    def _update_usb_pilot_status(self):
        """Only configuration verified here; hardware identification is separate."""
        try:
            selected = self._read_form()
        except (ValueError, LogValidationError):
            # Callsign/contest might not be filled in yet.
            model = self.radio_model_var.get()
            pilot_config = (model in usb_pilot_models() and
                            self.civ_transport_var.get() == "USB" and
                            self.radio_state_source_var.get() == "CIV" and
                            self.audio_source_var.get() == "USB_AUDIO" and
                            self.keying_source_var.get() == "CIV" and
                            not self.keying_port_var.get().strip())
        else:
            pilot_config = is_usb_pilot_settings(selected)
        self.usb_pilot_var.set("USB直結パイロット：設定対象（RF送信は禁止）" if pilot_config else
                               "USB直結パイロット：未適用／別接続方式（必要なら適用ボタンを押してください）")

    def _apply_usb_pilot(self):
        """Switch to one USB cable without touching a CI-V TX command."""
        selected = self.radio_model_var.get()
        if selected not in usb_pilot_models():
            messagebox.showerror("USB直結パイロット",
                                 f"{selected}のUSB CI-V・Audio・CW 17h対応を確認できません。",
                                 parent=self.root)
            return
        self._stop_rx()
        self._disconnect_radio()  # clear stale band, ID, and candidates
        self.radio_model_var.set(selected)
        self.civ_transport_var.set("USB")
        self.radio_state_source_var.set("CIV")
        self.audio_source_var.set("USB_AUDIO")
        self.keying_source_var.set("CIV")
        self.keying_port_var.set("")
        self.manual_frequency_var.set("")
        self.manual_mode_var.set("CW")
        self._update_transport_buttons()
        self._update_source_controls()
        self._update_usb_pilot_status()
        self.notice_var.set("USB直結設定を適用しました。設定保存→無線機確認→USB受信開始の順で検証。RF送信は禁止。")

    def _open_pilot_simulation(self):
        """Launch a strictly offline CQ/one-station QSO rehearsal window."""
        dialog = tk.Toplevel(self.root)
        mode = self.operation_mode_var.get()
        dialog.title(f"USB直結パイロット / {'S&P（CQ応答）' if mode == 'S_AND_P' else 'RUN（CQ送信）'}模擬QSO")
        dialog.geometry("700x470")
        dialog.minsize(540, 370)
        frame = ttk.Frame(dialog, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="※すべて模擬データです。CI-Vに書き込まず、交信ログも記録しません。",
                  foreground="#9b3b3b", wraplength=640).pack(anchor="w")
        call_line = ttk.Frame(frame)
        call_line.pack(fill="x", pady=(12, 5))
        ttk.Label(call_line, text="他局のCQ" if mode == "S_AND_P" else "受信した呼出（複数局可）").pack(side="left")
        call_var = tk.StringVar(value="CQ TEST DE JA2BBB JA2BBB K" if mode == "S_AND_P" else "JA2BBB JR1XYZ")
        ttk.Entry(call_line, textvariable=call_var).pack(side="left", fill="x", expand=True, padx=8)
        nr_line = ttk.Frame(frame)
        nr_line.pack(fill="x", pady=5)
        ttk.Label(nr_line, text="CQ局からの受信NR" if mode == "S_AND_P" else "選択局からの受信NR").pack(side="left")
        nr_var = tk.StringVar(value="5NN 10M")
        ttk.Entry(nr_line, textvariable=nr_var).pack(side="left", fill="x", expand=True, padx=8)
        pickup_var = tk.StringVar(value="JA1AAA 5NN 10M")
        complete_var = tk.StringVar(value="TU")
        if mode == "S_AND_P":
            pickup_line = ttk.Frame(frame)
            pickup_line.pack(fill="x", pady=5)
            ttk.Label(pickup_line, text="CQ局の呼び返し（自局コール必須）").pack(side="left")
            ttk.Entry(pickup_line, textvariable=pickup_var).pack(side="left", fill="x", expand=True, padx=8)
            done_line = ttk.Frame(frame)
            done_line.pack(fill="x", pady=5)
            ttk.Label(done_line, text="相手局の完了承認").pack(side="left")
            ttk.Entry(done_line, textvariable=complete_var).pack(side="left", fill="x", expand=True, padx=8)
        output = tk.Text(frame, wrap="word", height=13, state="disabled")
        output.pack(fill="both", expand=True, pady=(12, 0))

        def run_demo():
            output.configure(state="normal")
            output.delete("1.0", "end")
            try:
                if self.settings is None:
                    raise PilotRejected("自局情報・コンテスト開催期間を設定保存してください")
                if mode != self.settings.operation_mode:
                    raise PilotRejected("選択した運用方式を設定保存してから模擬実行してください")
                # Simulated frequency only; this never proves real radio tuning.
                if mode == "S_AND_P":
                    result = simulate_sp_qso(self.settings, self.storage,
                        decoded_cq=call_var.get(), decoded_pickup=pickup_var.get(),
                        decoded_exchange=nr_var.get(), decoded_completion=complete_var.get())
                else:
                    result = simulate_qso(self.settings, self.storage,
                        decoded_calls=call_var.get(), decoded_exchange=nr_var.get())
                output.insert("end", f"【完全オフライン模擬試験 / {'S&P' if mode == 'S_AND_P' else 'RUN'}】\n"
                              f"選択局: {result.selected_callsign}\n"
                              f"仮想時刻: {result.simulated_time_jst:%Y-%m-%d %H:%M JST}\n\n")
                for item in result.trace:
                    output.insert("end", f"{item.direction}: {item.message}\n")
                if mode == "S_AND_P":
                    if result.preview_qso is None:
                        output.insert("end", f"\n模擬交信は未成立（{result.status}）。待受・再呼出しが必要です。\n")
                    else:
                        output.insert("end", "\n自局の呼出が採用され、模擬交信が成立しました。\n")
                output.insert("end", "\nQSOデータは画面表示のみ。実交信ログへの登録なし。\n")
            except (PilotRejected, ValueError, OSError) as exc:
                output.insert("end", f"模擬試験を実行できません: {exc}\n")
            finally:
                output.configure(state="disabled")

        ttk.Button(frame, text="模擬QSO実行（送信なし）", command=run_demo).pack(anchor="w", pady=(9, 0))
        return dialog

    def _update_transport_buttons(self):
        model = BY_NAME.get(self.radio_model_var.get())
        supports_bt = bool(model and model.bluetooth_spp_civ and self.radio_state_source_var.get() == "CIV")
        if not supports_bt:
            self.civ_transport_var.set("USB")
        self.bt_button.configure(state="normal" if supports_bt else "disabled")

    def _on_radio_model_change(self, _event=None):
        self._disconnect_radio()
        self._update_transport_buttons()
        self._update_usb_pilot_status()
        profile = BY_NAME.get(self.radio_model_var.get())
        self.radio_ident_var.set(f"{profile.name if profile else '不明'}：未確認（識別コードを取得してください）")
        self.notice_var.set("機種変更：設定を保存後、無線機確認でCI-V 19 00を実行してください。")

    def _update_source_controls(self):
        manual = self.radio_state_source_var.get() == "MANUAL"
        self.radio_connect_button.configure(state="disabled" if manual else "normal")
        self.manual_freq_entry.configure(state="normal" if manual else "disabled")
        self.manual_mode_combo.configure(state="readonly" if manual else "disabled")
        self.manual_confirm_button.configure(state="normal" if manual else "disabled")
        self.keying_civ_button.configure(state="disabled" if manual else "normal")
        if manual and not self._manual_confirmed:
            self.radio_var.set("手動周波数未確定（実機のダイヤルは取得できません）")
            self.radio_ident_var.set("CI-V未確認：手動設定（無線機確認は使いません）")

    def _invalidate_manual_on_edit(self, *_args):
        if self.radio_state_source_var.get() != "MANUAL":
            return
        if not self._manual_confirmed:
            return
        self._manual_confirmed = False
        self.radio_state = None
        self.selected_station = None
        self.candidate_tracker.clear()
        if self.rx_monitor is not None:
            self.rx_monitor.invalidate()
        if self.deepcw_live is not None:
            self.deepcw_live.invalidate()
            self._stop_deepcw_live()
        self._refresh_candidates()
        self.radio_var.set("手動周波数変更：再保存・再確定が必要です（送信禁止）")
        self._update_worked_status()

    def _on_radio_source_change(self):
        self._disconnect_radio()
        self._manual_confirmed = False
        if self.radio_state_source_var.get() == "MANUAL":
            self.keying_source_var.set("USB_KEY")
        elif self.radio_model_var.get() == MANUAL_RADIO_MODEL:
            self.radio_model_var.set("IC-7300")
        self._update_transport_buttons()
        self._update_source_controls()
        self._update_usb_pilot_status()

    def _confirm_manual_frequency(self):
        try:
            value = self._read_form()
            if self.settings != value:
                raise LogValidationError("設定を保存してから手動周波数を確定してください。")
            if value.radio_state_source != "MANUAL":
                raise LogValidationError("手動固定モードではありません。")
            radio = manual_radio_state(value.manual_frequency_mhz, value.manual_cw_mode)
            if radio.band != value.band:
                raise LogValidationError("周波数とバンド設定が一致しません。")
        except (LogValidationError, ValueError) as exc:
            messagebox.showerror("手動周波数確定", str(exc), parent=self.root)
            return
        self._disconnect_radio()  # discard CI-V credentials and stale candidates
        self.radio_state = radio
        self._manual_confirmed = True
        self.radio_ident_var.set("CI-V未確認：手動確定（実機周波数は未検証）")
        warning = "CWコンテスト帯域内" if radio.in_cw_contest_segment and not radio.edge_warning else "周波数帯域・境界を要確認"
        self.radio_var.set(f"手動固定 {radio.frequency_label} / {radio.mode} / {warning}（送信禁止）")
        self._update_worked_status()
        self._refresh_candidates()

    def _audio_device_id(self) -> int:
        value = self.audio_device_var.get().strip()
        if value in self._audio_devices:
            return self._audio_devices[value]
        if not value:
            return -1
        try:
            return int(value.split(":", 1)[0])
        except ValueError as exc:
            raise LogValidationError("USB Audioデバイスを一覧から選択してください。") from exc

    def _refresh_audio_devices(self):
        try:
            from .audio_usb import list_devices
            devices = list_devices()
        except Exception as exc:
            messagebox.showerror("音声デバイス", str(exc), parent=self.root)
            return
        self._audio_devices = {f"{i}: {name}": i for i, name, _ in devices}
        self.audio_box.configure(values=list(self._audio_devices))
        selected = self._audio_device_id()
        for name, number in self._audio_devices.items():
            if selected == number:
                self.audio_device_var.set(name)
                break
        self.rx_var.set(f"録音入力 {len(devices)} 件（USB AudioまたはLINE INを選択）")

    @property
    def _deepcw_paths_file(self) -> Path:
        return self.storage.base_dir / "deepcw_paths.json"

    def _load_deepcw_paths(self):
        try:
            raw = json.loads(self._deepcw_paths_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            for key, var in (("python_exe", self.deepcw_python_var),
                             ("decoder_script", self.deepcw_decoder_var),
                             ("model", self.deepcw_model_var),
                             ("metadata", self.deepcw_metadata_var)):
                if isinstance(raw.get(key), str):
                    var.set(raw[key])
        except (OSError, ValueError):
            # Missing/corrupt optional paths do not break USB receive.
            return

    def _save_deepcw_paths(self):
        path = self._deepcw_paths_file
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        raw = {"python_exe": self.deepcw_python_var.get(),
               "decoder_script": self.deepcw_decoder_var.get(),
               "model": self.deepcw_model_var.get(),
               "metadata": self.deepcw_metadata_var.get()}
        temp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)

    def _browse_deepcw(self, variable, title, filetypes):
        path = filedialog.askopenfilename(parent=self.root, title=title, filetypes=filetypes)
        if path:
            variable.set(path)

    def _start_sp_wav_replay(self):
        """Select an existing RX WAV; replay without radio, keys or logger writes."""
        try:
            if self.settings is None or self.settings.operation_mode != "S_AND_P":
                raise ValueError("設定保存済みのS&Pモードで実行してください")
            if self._read_form() != self.settings:
                raise ValueError("設定変更は保存してからリプレイを開始してください")
            if self.deepcw_live is not None or self.rx_monitor is not None:
                raise ValueError("録音リプレイ中はライブ受信を停止してください")
            if self.replay_thread is not None and self.replay_thread.is_alive():
                raise ValueError("録音リプレイはすでに実行中です")
            config = DeepCWLiveConfig(Path(self.deepcw_python_var.get()),
                                      Path(self.deepcw_decoder_var.get()),
                                      Path(self.deepcw_model_var.get()),
                                      Path(self.deepcw_metadata_var.get())).checked()
            positions = self.replay_times_var.get().strip().replace(",", " ").split()
            actions = tuple(float(t) for t in positions)
            if any(not (0 <= t < 86400) for t in actions) or actions != tuple(sorted(actions)):
                raise ValueError("模擬送信時刻は0秒以上の昇順で指定してください")
            wav = filedialog.askopenfilename(parent=self.root, title="DeepCW検証用のCW録音WAVを選択",
                                             filetypes=[("WAV音声", "*.wav")])
            if not wav:
                return
            from datetime import timezone
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            output = self.storage.base_dir / "diagnostics" / f"sp_replay_{stamp}.jsonl"
            station, nr, band = self.settings.station_callsign, self.settings.sent_nr, self.settings.band
            self.diagnostics_var.set(f"WAVリプレイ中：{Path(wav).name} / {output}")
            def task():
                try:
                    result = replay_sp_wav(wav, config, station, nr, band, output,
                                           operator_actions=actions)
                    self.replay_results.put(("success", result))
                except Exception as exc:
                    self.replay_results.put(("error", str(exc)))
            self.replay_thread = Thread(target=task, daemon=True, name="S&P-WAV-Replay")
            self.replay_thread.start()
        except (ValueError, OSError, RuntimeError) as exc:
            messagebox.showerror("WAVリプレイ", str(exc), parent=self.root)

    def _poll_replay_results(self):
        if self._closing:
            return
        try:
            while True:
                kind, payload = self.replay_results.get_nowait()
                if kind == "success":
                    result = payload
                    self.diagnostics_var.set(
                        f"WAV検証終了: {result['state']} / CQ候補={result['selected_calls']} / "
                        f"呼び返し={result['pickups']} / 認識エラー={result['errors']} / 保存: {result['trace']}")
                else:
                    self.diagnostics_var.set(f"WAV検証失敗: {payload}")
        except Empty:
            pass
        self._schedule_poll(350, self._poll_replay_results)

    def _start_deepcw_live(self):
        """Start receive-only DeepCW and attach it to existing USB Audio stream."""
        try:
            if self.settings is None or self.settings.operation_mode != "S_AND_P":
                raise ValueError("設定保存済みのS&Pモードで実行してください")
            if self._read_form() != self.settings:
                raise ValueError("設定内容を保存してから開始してください")
            if self.settings.radio_state_source == "CIV" and self.verified_radio_model is None:
                raise ValueError("無線機確認を完了してから開始してください")
            if self.radio_state is None or self.radio_state.band is None or not self.radio_state.cw_mode:
                raise ValueError("実機CW周波数・モードを取得してから開始してください")
            config = DeepCWLiveConfig(Path(self.deepcw_python_var.get()),
                                      Path(self.deepcw_decoder_var.get()),
                                      Path(self.deepcw_model_var.get()),
                                      Path(self.deepcw_metadata_var.get())).checked()
            def already_worked(call):
                # Live preview is safe outside contest hours; this is strictly
                # the same-band duplicate check, not a TX authorization gate.
                return self.storage.already_worked(self.settings, call, self.radio_state.band)
            self._stop_deepcw_live()
            if self.rx_monitor is None:
                self._start_rx()
                if self.rx_monitor is None:
                    return
            client = DeepCWLiveClient(config, self.rx_events)
            client.start()
            self.deepcw_live = client
            self.sp_live = SPLiveCoordinator(self.settings.station_callsign, self.settings.sent_nr,
                                             self.radio_state.band, worked=already_worked)
            try:
                from datetime import timezone
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                self.rx_trace = RxTrace(self.storage.base_dir / "diagnostics" / f"sp_live_{stamp}.jsonl")
                self.rx_trace.record("session_config", station=self.settings.station_callsign,
                                     band=self.radio_state.band, mode=self.settings.operation_mode,
                                     hardware="receive_only", transmit_enabled=False)
                self.diagnostics_var.set(f"受信診断ログ: {self.rx_trace.path}")
            except OSError as exc:
                self.rx_trace = None
                self.notice_var.set(f"受信診断記録の開始に失敗: {exc}")
            self.rx_monitor.audio_sink = client.feed_pcm
            try:
                self._save_deepcw_paths()
            except OSError as exc:
                self.sp_live_var.set(f"DeepCW設定保存失敗: {exc}")
            else:
                self.sp_live_var.set("DeepCWを準備中（S&P受信専用・模擬送信のみ）")
        except (ValueError, OSError, RuntimeError) as exc:
            self._stop_deepcw_live()
            messagebox.showerror("DeepCWライブ", str(exc), parent=self.root)

    def _stop_deepcw_live(self):
        if self.rx_trace is not None:
            self.rx_trace.close()
            self.rx_trace = None
        if self.rx_monitor is not None:
            self.rx_monitor.audio_sink = None
        if self.deepcw_live is not None:
            self.deepcw_live.stop()
            self.deepcw_live = None
        self.sp_live = None
        self.sp_live_var.set("DeepCWライブ停止（送信禁止）")

    def _simulate_sp_tx(self):
        if self.sp_live is None:
            self.sp_live_var.set("まずDeepCWライブを開始してください（送信なし）")
            return
        result = self.sp_live.simulate_tx_step()
        if self.rx_trace is not None:
            self.rx_trace.record("simulated_tx_button", state=result.state,
                                 station=result.station, preview=result.tx_preview)
        self.sp_live_var.set(result.message +
                             (f" / 模擬送信文: {result.tx_preview}" if result.tx_preview else ""))

    def _start_rx(self):
        try:
            device, tone = self._audio_device_id(), int(self.audio_tone_var.get())
            if self.settings is None:
                raise LogValidationError("先に自局設定を保存してください。")
            if device != self.settings.audio_device or tone != self.settings.cw_tone_hz:
                raise LogValidationError("選択した音声デバイスと音程を設定保存してから開始してください。")
            receiver = AudioDecodeMonitor(device, tone, self.rx_events)
        except (ValueError, LogValidationError) as exc:
            messagebox.showerror("CW受信開始", str(exc), parent=self.root)
            return
        self._stop_rx()
        self.rx_events = Queue()
        receiver.events = self.rx_events
        self.rx_monitor = receiver
        origin = "アナログAF" if self.settings.audio_source == "ANALOG_AF" else "USB Audio"
        self.rx_var.set(f"{origin}受信中（8秒窓・4秒周期・送信なし）")
        receiver.start()

    def _stop_rx(self):
        self._stop_deepcw_live()
        if self.rx_monitor is not None:
            self.rx_monitor.stop()
            self.rx_monitor = None
        self.rx_var.set("PC CW受信停止中（送信禁止）")

    def _open_rx_wav(self):
        try:
            tone = int(self.audio_tone_var.get())
            if not 400 <= tone <= 1100:
                raise ValueError("トーン周波数は400～1100Hzで指定してください。")
        except ValueError as exc:
            messagebox.showerror("WAV試験", str(exc), parent=self.root)
            return
        filename = filedialog.askopenfilename(parent=self.root, title="CW WAVを選択",
                                              filetypes=[("WAV音声", "*.wav")])
        if not filename:
            return
        self.rx_var.set(f"WAV復号中：{Path(filename).name}")
        events = self.rx_events
        def job():
            try:
                events.put(decode_file(filename, tone))
            except Exception as exc:
                events.put(ReceiveUpdate(error=f"WAV読取失敗: {exc}"))
        Thread(target=job, daemon=True, name="CW-WAV-TEST").start()

    def _poll_rx_events(self):
        if self._closing:
            return
        try:
            while True:
                result = self.rx_events.get_nowait()
                if result.event == "audio_level":
                    continue  # Continuous level telemetry belongs in the IC-705 pilot window.
                if result.error:
                    if self.rx_trace is not None:
                        self.rx_trace.record("decoder_error" if result.origin == "DeepCW LIVE" else "audio_error",
                                             message=result.error, origin=result.origin)
                    if result.origin == "DeepCW LIVE":
                        self.sp_live_var.set(result.error)
                        if self.sp_live is not None and any(word in result.error for word in (
                                "終了", "遅延", "停止", "失敗", "モデル", "超過", "条件変更", "リセット")):
                            self.sp_live.reset(result.error)
                    self.rx_var.set(result.error)
                    if result.origin != "DeepCW LIVE" and "PC音声監視を終了" in result.error:
                        self._stop_deepcw_live()
                    if result.origin != "DeepCW LIVE" and ("オーバーフロー" in result.error or "クリッピング" in result.error):
                        if self.deepcw_live is not None:
                            self.deepcw_live.invalidate()
                        if self.sp_live is not None:
                            self.sp_live.reset("音声入力異常")
                    if "停止" in result.error or "オーバーフロー" in result.error or "クリッピング" in result.error:
                        self.candidate_tracker.clear()
                else:
                    if result.origin == "DeepCW LIVE":
                        if self.rx_trace is not None and (result.event == "ready" or result.text):
                            self.rx_trace.record("decoder_ready" if result.event == "ready" else "rx_text",
                                                 text=result.text, audio_seconds=result.audio_seconds)
                        if self.sp_live is not None and result.text:
                            old = self.sp_live.session.state.name
                            status = self.sp_live.observe(result.text)
                            if self.rx_trace is not None and status.state != old:
                                self.rx_trace.record("sp_transition", from_state=old, to_state=status.state,
                                                     station=status.station)
                            self.sp_live_var.set(status.message +
                                (f" / 対象: {status.station}" if status.station else ""))
                        elif self.sp_live is not None:
                            self.sp_live_var.set("DeepCWモデル起動済み・CQ受信待ち（送信禁止）")
                    self.rx_text_var.set(f"{result.origin}復号: {result.text or '--'}  "
                                         f"/ {result.wpm or '--'} WPM")
                    self.candidate_tracker.observe(result.text)
                    self.rx_var.set("受信候補を更新（オペレーター確認必須 / 送信禁止）")
                self._refresh_candidates()
        except Empty:
            pass
        self._schedule_poll(300, self._poll_rx_events)

    def _refresh_candidates(self):
        tree = self.candidate_tree
        if tree is None or not tree.winfo_exists():
            return
        for child in tree.get_children():
            tree.delete(child)
        for call, count in self.candidate_tracker.candidates():
            if self.settings is None:
                status = "自局設定未保存"
            else:
                try:
                    status = evaluate_candidates(self.storage, self.settings, self.radio_state,
                                                 [call])[0].reason
                except Exception as exc:
                    status = f"判定エラー: {exc}"
            tree.insert("", "end", values=(call, count, status))

    def _choose_candidate(self, _event=None):
        if self.candidate_tree is None:
            return
        selection = self.candidate_tree.selection()
        if selection:
            values = self.candidate_tree.item(selection[0])["values"]
            if values:
                self.other_call_var.set(str(values[0]))
                self.notice_var.set("復号候補を手動登録欄へ転記。交信成立・NRを確認してから登録してください。")

    def _on_nr_inputs_changed(self, *_args):
        self._auto_update_nr()

    def _auto_update_nr(self):
        """Preview + synchronize source-derived NR; clear stale values on bad inputs."""
        place, power, override = (self.place_code_var.get().strip(), self.power_w_var.get().strip(),
                                  self.area_override_var.get().strip())
        if not (place or power or override):
            self.nr_generation_var.set("手動送信NRを維持。運用地・出力(W)入力で自動生成します。")
            return
        try:
            contest = LABEL_TO_CONTEST.get(self.contest_var.get(), "")
            nr = generate_sent_nr(contest, self.band_var.get(), place, power, override)
        except LogValidationError as exc:
            self.nr_var.set("")
            self.nr_generation_var.set(f"自動生成できません: {exc}")
        else:
            self.nr_var.set(nr)
            self.nr_generation_var.set(f"自動生成NR: {nr} ／ 送信内容: {format_sent_exchange(nr)}")

    def _refresh_band_choices(self):
        contest_id = LABEL_TO_CONTEST.get(self.contest_var.get(), "ALL_JA")
        bands = sorted(ALLOWED_BANDS[contest_id], key=float)
        self.band_box.configure(values=bands)
        if self.band_var.get() not in bands:
            self.band_var.set("7" if "7" in bands else bands[0])

    def _read_form(self) -> DesktopSettings:
        contest_id = LABEL_TO_CONTEST.get(self.contest_var.get(), "")
        return DesktopSettings(self.call_var.get(), contest_id, self.nr_var.get(),
                               self.band_var.get(), self.start_var.get(),
                               self.end_var.get(), self.civ_var.get(),
                               self._audio_device_id(), int(self.audio_tone_var.get()),
                               self.radio_model_var.get(), self.civ_transport_var.get(),
                               self.address_override_var.get(),
                               self.audio_source_var.get(), self.radio_state_source_var.get(),
                               self.manual_frequency_var.get(), self.manual_mode_var.get(),
                               self.keying_source_var.get(), self.keying_port_var.get(),
                               self.external_logger_var.get(),
                               self.operation_mode_var.get(), self.place_code_var.get(),
                               self.power_w_var.get(), self.area_override_var.get()).checked()

    def _show_export_status(self, *, success: str | None = None, error: str | None = None):
        if error:
            self.external_log_var.set("外部ログ出力失敗（内部ログは維持）: " + error)
            return
        if self.settings is None or self.settings.external_logger == "NONE":
            self.external_log_var.set("外部ロギング: 未使用（内部SQLiteへ記録）")
            return
        dest = self.storage.external_export_path(self.settings)
        self.external_log_var.set(success or
            f"{self.settings.external_logger} 取込用ファイル: {dest.name}（アプリへ自動登録は未検証）")

    def _export_external(self):
        if self.settings is None:
            messagebox.showerror("外部ログ出力", "先に自局設定を保存してください。", parent=self.log_window)
            return
        if self.settings.external_logger == "NONE":
            messagebox.showinfo("外部ログ出力", "設定画面でCTESTWINまたはzLogを選択して保存してください。",
                                parent=self.log_window)
            return
        try:
            path = self.storage.export_external(self.settings)
        except (OSError, LogValidationError, sqlite3.DatabaseError) as exc:
            self._show_export_status(error=str(exc))
            messagebox.showerror("外部ログ出力", str(exc), parent=self.log_window)
            return
        self._show_export_status(success=f"取込ファイル更新: {path}（外部ソフトで取り込んでください）")
        messagebox.showinfo(
            "外部ログ出力",
            f"取り込み用ファイルを更新しました。\n{path}\n\n"
            "CTESTWIN/zLog側でインポートしてください。\n"
            "同じ全件ファイルの重複インポートにご注意ください。",
            parent=self.log_window,
        )

    def _on_save(self):
        try:
            # Keep manual band derived from the exact entered frequency.
            if self.radio_state_source_var.get() == "MANUAL":
                manual = manual_radio_state(self.manual_frequency_var.get(), self.manual_mode_var.get())
                if manual.band not in ALLOWED_BANDS[LABEL_TO_CONTEST.get(self.contest_var.get(), "ALL_JA")]:
                    raise LogValidationError("選択したコンテストにない周波数帯です。")
                self.band_var.set(manual.band)
            value = self.storage.save_settings(self._read_form())
        except (OSError, LogValidationError, TypeError, ValueError) as exc:
            messagebox.showerror("設定エラー", str(exc), parent=self.root)
            return
        previous = self.settings
        self.settings = value
        self.call_var.set(value.station_callsign)
        self.nr_var.set(value.sent_nr)
        self.place_code_var.set(value.operation_place_code)
        self.power_w_var.set(value.transmit_power_w)
        self.area_override_var.set(value.all_ja_area_override)
        self.start_var.set(value.contest_start_jst)
        self.end_var.set(value.contest_end_jst)
        self.civ_var.set(value.civ_port)
        self.radio_model_var.set(value.radio_model)
        self.civ_transport_var.set(value.civ_transport)
        self.address_override_var.set(value.civ_address_override)
        self.audio_source_var.set(value.audio_source)
        self.radio_state_source_var.set(value.radio_state_source)
        self.manual_frequency_var.set(value.manual_frequency_mhz)
        self.manual_mode_var.set(value.manual_cw_mode)
        self.keying_source_var.set(value.keying_source)
        self.keying_port_var.set(value.keying_port)
        self.external_logger_var.set(value.external_logger)
        self.operation_mode_var.set(value.operation_mode)
        # Changing the target logger must export already-confirmed historical QSOs.
        if value.external_logger != "NONE":
            try:
                destination = self.storage.export_external(value)
                self._show_export_status(success=f"取込用ファイル更新: {destination.name}（外部アプリへの反映は未確認）")
            except (OSError, LogValidationError, sqlite3.DatabaseError) as exc:
                self._show_export_status(error=str(exc))
                messagebox.showwarning("外部ログ出力", "設定は保存済みですが外部ログ出力に失敗: " + str(exc),
                                       parent=self.root)
        else:
            self._show_export_status()
        self._update_transport_buttons()
        self._update_source_controls()
        self._update_usb_pilot_status()
        self.audio_tone_var.set(str(value.cw_tone_hz))
        self._update_worked_status()
        self.notice_var.set(f"設定保存済み: {value.station_callsign} / {value.sent_nr} ・送信禁止")
        if previous != value:
            self._manual_confirmed = False
            self._stop_rx()
            self.candidate_tracker.clear()
            self._refresh_candidates()
            self._disconnect_radio()  # invalidate the old profile/port context
            self._update_source_controls()
            self._log_stamp = None
            self._refresh_log(force=True)

    def _open_ic705_receive_pilot(self):
        """Independent RX-only validation; no station/contest setup required."""
        from .ic705_pilot_gui import IC705ReceivePilotWindow
        return IC705ReceivePilotWindow(self.root, self.storage)

    def _open_virtual_contest(self):
        """Launch isolated app process; never pass the real storage/settings."""
        import subprocess
        import sys
        args = [sys.executable]
        if not getattr(sys, "frozen", False):
            args.append(str(Path(__file__).resolve().parents[2]/"scripts/run_desktop.py"))
        args.append("--virtual-contest")
        try:
            return subprocess.Popen(args)
        except OSError as exc:
            messagebox.showerror("仮想試験起動",str(exc),parent=self.root)

    def _connect_radio(self):
        try:
            settings = self._read_form()
            if self.settings != settings:
                raise LogValidationError("設定を保存してからCI-Vへ接続してください。")
            if settings.radio_state_source != "CIV":
                raise LogValidationError("手動固定モードではCI-V確認を行いません。")
            if not settings.civ_port:
                raise LogValidationError("COMポートを指定してください。")
        except LogValidationError as exc:
            messagebox.showerror("CI-V接続", str(exc), parent=self.root)
            return
        self._disconnect_radio()
        self.radio_events = Queue()  # old worker events cannot revive stale state
        self.radio_monitor = RadioMonitor(settings.civ_port, self.radio_events,
                                          model=settings.radio_model,
                                          transport=settings.civ_transport,
                                          address_override=settings.civ_address_override)
        self.radio_ident_var.set("19 00 無線機識別を実行中…")
        self.radio_var.set(f"{settings.civ_port} 接続確認中…（送信禁止）")
        self.radio_monitor.start()

    def _disconnect_radio(self):
        self._stop_deepcw_live()
        if self.radio_monitor is not None:
            self.radio_monitor.stop()
            self.radio_monitor = None
        self.radio_state = None
        self._manual_confirmed = False
        self.verified_radio_model = None
        self.radio_ident_var.set("無線機未確認（送信禁止）")
        self.selected_station = None
        self.candidate_tracker.clear()
        if self.rx_monitor is not None:
            self.rx_monitor.invalidate()
        if self.deepcw_live is not None:
            self.deepcw_live.invalidate()
            self._stop_deepcw_live()
        self._refresh_candidates()
        self.radio_var.set("CI-V未接続（受信状態不明 / 自動送信禁止）")
        self._update_worked_status()

    def _poll_radio_events(self):
        if self._closing:
            return
        if self.radio_state_source_var.get() == "MANUAL":
            # Events from a previously stopped CI-V worker can arrive late.
            while not self.radio_events.empty():
                try:
                    self.radio_events.get_nowait()
                except Empty:
                    break
            self._schedule_poll(200, self._poll_radio_events)
            return
        try:
            while True:
                update = self.radio_events.get_nowait()
                previous = self.radio_state
                if update.identified_model and update.detected_id is not None:
                    self.verified_radio_model = update.identified_model
                    self.radio_ident_var.set(f"確認済み: {update.identified_model} / ID {update.detected_id:02X}h / {self.civ_transport_var.get()}")
                if update.state is None and not update.error and update.identified_model:
                    continue  # recognition handshake, no frequency yet
                self.radio_state = update.state
                if update.state is not None:
                    state = update.state
                    if previous and (previous.frequency_hz != state.frequency_hz or previous.mode != state.mode):
                        self.selected_station = None
                        self.candidate_tracker.clear()
                        if self.rx_monitor is not None:
                            self.rx_monitor.invalidate()
                        self._stop_deepcw_live()
                        self._refresh_candidates()
                        self.notice_var.set("周波数またはモード変更：旧受信候補を破棄しました（送信禁止）")
                    warning = "CWコンテスト帯域内" if state.in_cw_contest_segment else "CWコンテスト帯域外"
                    if state.edge_warning:
                        warning = "帯域境界付近・要確認"
                    if not state.cw_mode:
                        warning = "CW以外・対象外"
                    self.radio_var.set(f"{self.verified_radio_model or 'ICOM'} {state.frequency_label}  {state.mode}  "
                                       f"{state.band or '帯域不明'}MHz / {warning}")
                else:
                    self.verified_radio_model = None
                    self.radio_ident_var.set("無線機確認失敗・切断（送信禁止）")
                    self.selected_station = None
                    self.candidate_tracker.clear()
                    if self.rx_monitor is not None:
                        self.rx_monitor.invalidate()
                    self._stop_deepcw_live()
                    self._refresh_candidates()
                    self.radio_var.set(update.error or "CI-V取得失敗（自動送信禁止）")
                self._update_worked_status()
        except Empty:
            pass
        self._schedule_poll(200, self._poll_radio_events)

    def _update_worked_status(self):
        if self.settings is None:
            self.worked_var.set("自局情報未設定")
            return
        if self.settings.contest_window is None:
            self.worked_var.set("開催期間未設定：交信済み局の自動除外は停止")
            return
        state = self.radio_state
        if state is None or state.band is None:
            self.worked_var.set("周波数情報なし：バンド別自動判定停止")
            return
        if not state.eligible_for(self.settings.contest_id,
                                  include_vhf_uhf=self.settings.radio_state_source == "MANUAL"):
            self.worked_var.set("CWコンテスト帯域外・モード不一致：自動判定停止")
            return
        try:
            count = self.storage.worked_count(self.settings, state.band)
            self.worked_var.set(f"{state.band}MHzの交信済み局: {count}局（同一バンドで除外）")
        except (OSError, LogValidationError, sqlite3.DatabaseError) as exc:
            self.worked_var.set(f"ログ照合不可：{exc}")

    def open_log_window(self):
        if self._closing:
            return
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        window = tk.Toplevel(self.root)
        self.log_window = window
        window.title("交信ログ（自動更新） - ICOM CW")
        window.geometry("1050x620+675+70")
        window.minsize(750, 470)
        window.protocol("WM_DELETE_WINDOW", self._close_log_window)
        outer = ttk.Frame(window, padding=12)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="交信ログ（内部SQLite + CSV同期・1秒ごと）", font=("Yu Gothic UI" if os.name == "nt" else "TkDefaultFont", 13, "bold")).pack(anchor="w")
        ttk.Label(outer, textvariable=self.log_summary_var).pack(anchor="w", pady=(4, 8))
        table_frame = ttk.Frame(outer)
        table_frame.pack(fill="both", expand=True)
        columns = ("time", "freq", "band", "call", "sent", "received", "rst", "status")
        tree = ttk.Treeview(table_frame, columns=columns, show="headings", height=10)
        self.tree = tree
        for key, label, width in (("time", "時刻 (JST)", 160),
                                  ("freq", "周波数 (MHz)", 110), ("band", "バンド", 65),
                                  ("call", "相手コール", 115), ("sent", "送信NR", 100),
                                  ("received", "受信NR", 100), ("rst", "RST", 70),
                                  ("status", "状態", 90)):
            tree.heading(key, text=label)
            tree.column(key, width=width, minwidth=60, stretch=key == "time")
        tree.tag_configure("duplicate", foreground="#9a601d")
        tree.tag_configure("incomplete", foreground="#9b3b3b")
        sy = ttk.Scrollbar(table_frame, orient="vertical", command=tree.yview)
        sx = ttk.Scrollbar(table_frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        tree.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        candidates = ttk.LabelFrame(outer, text="CW受信候補（候補をダブルクリック→手動登録欄へ転記、QSO自動成立ではありません）", padding=7)
        candidates.pack(fill="x", pady=(8, 0))
        self.candidate_tree = ttk.Treeview(candidates, columns=("call", "count", "status"),
                                           show="headings", height=3)
        for key, title, width in (("call", "候補局", 150), ("count", "検出回数", 80),
                                  ("status", "選択判定", 500)):
            self.candidate_tree.heading(key, text=title)
            self.candidate_tree.column(key, width=width, stretch=key=="status")
        self.candidate_tree.pack(fill="x")
        self.candidate_tree.bind("<Double-1>", self._choose_candidate)
        self._refresh_candidates()
        manual = ttk.LabelFrame(outer, text="交信成立を確認したQSOを手動登録（受信内容からの自動確定は行いません）", padding=9)
        manual.pack(fill="x", pady=(10, 0))
        ttk.Label(manual, text="相手局").pack(side="left")
        ttk.Entry(manual, textvariable=self.other_call_var, width=14).pack(side="left", padx=(4, 12))
        ttk.Label(manual, text="受信NR").pack(side="left")
        ttk.Entry(manual, textvariable=self.other_nr_var, width=12).pack(side="left", padx=(4, 12))
        ttk.Label(manual, text="RST").pack(side="left")
        ttk.Entry(manual, textvariable=self.other_rst_var, width=5).pack(side="left", padx=(4, 12))
        ttk.Button(manual, text="QSOを登録", command=self._add_qso).pack(side="left")
        control = ttk.Frame(outer)
        control.pack(fill="x", pady=(10, 0))
        ttk.Button(control, text="CSVの保存場所を開く", command=self._open_folder).pack(side="left")
        ttk.Button(control, text="既存ログ用ファイル出力", command=self._export_external).pack(side="left", padx=(10, 0))
        ttk.Label(control, text="※「重複候補」は表示用の簡易判定。公式得点ではありません。", foreground="#505c6b").pack(side="left", padx=12)
        self._log_stamp = None
        self._refresh_log(force=True)

    def _close_log_window(self):
        if self.log_window is not None:
            self.log_window.destroy()
        self.log_window = None
        self.tree = None
        self.candidate_tree = None

    def _refresh_log(self, *, force: bool = False):
        if self.log_window is None or not self.log_window.winfo_exists() or self.tree is None:
            return
        if self.settings is None:
            self.log_summary_var.set("設定画面で自局コールサイン・コンテストナンバーを保存してください。")
            for item in self.tree.get_children():
                self.tree.delete(item)
            return
        path = self.storage.log_path(self.settings)
        try:
            records = self.storage.list_records(self.settings)
            qsos = [r.qso for r in records]
            rows = summarize_live_log(qsos)
        except (OSError, LogValidationError, ValueError, sqlite3.DatabaseError) as exc:
            self.log_summary_var.set(f"ログ読み込みエラー: {exc}")
            return
        self._log_stamp = None  # SQLite is monitored; no CSV mtime cache
        existing_selection = self.tree.selection()
        selected_index = self.tree.index(existing_selection[0]) if existing_selection else -1
        for item in self.tree.get_children():
            self.tree.delete(item)
        for record, (qso, status) in zip(records, rows):
            rowtag = "duplicate" if status == "重複候補" else "incomplete" if status == "未完了" else ""
            self.tree.insert("", "end", values=(
                qso.time_jst.strftime("%Y-%m-%d %H:%M:%S"),
                f"{record.frequency_hz / 1e6:.6f}" if record.frequency_hz else "--", qso.band,
                qso.callsign, qso.sent_nr, qso.rcvd_nr,
                f"{qso.sent_rst}/{qso.rcvd_rst}", status,
            ), tags=(rowtag,) if rowtag else ())
        if selected_index >= 0 and selected_index < len(rows):
            self.tree.selection_set(self.tree.get_children()[selected_index])
        complete = sum(q.completed for q in qsos)
        duplicates = sum(status == "重複候補" for _, status in rows)
        self.log_summary_var.set(
            f"自局 {self.settings.station_callsign}　{CONTEST_LABELS[self.settings.contest_id]}　"
            f"計 {len(qsos)} 件（完了 {complete} / 重複候補 {duplicates}）　"
            f"保存先: {path.name}"
        )

    def _poll_log(self):
        if self._closing:
            return
        self._refresh_log()
        self._update_worked_status()
        self._schedule_poll(1000, self._poll_log)

    def _add_qso(self):
        if self.settings is None:
            messagebox.showerror("設定未保存", "先に自局設定を保存してください。", parent=self.log_window)
            return
        try:
            live = self.radio_state
            if self.settings.radio_state_source == "MANUAL" and not self._manual_confirmed:
                raise LogValidationError("手動周波数を保存・確定してからQSO登録してください。")
            if live is not None and not live.eligible_for(self.settings.contest_id,
                   include_vhf_uhf=self.settings.radio_state_source == "MANUAL"):
                raise LogValidationError("周波数またはモードがCWコンテスト条件外です。登録を中止しました。")
            actual_band = live.band if live is not None else self.settings.band
            qso = QSO(
                time_jst=datetime.now(JST), band=actual_band,
                mode="CW", callsign=self.other_call_var.get().strip().upper(),
                sent_rst=DEFAULT_CW_RST, sent_nr=self.settings.sent_nr,
                rcvd_rst=self.other_rst_var.get().strip(),
                rcvd_nr=self.other_nr_var.get().strip().upper().replace(" ", ""),
                completed=True,
            )
            # Validate *before* asking whether to commit.
            if not qso.callsign or not qso.rcvd_nr:
                raise LogValidationError("相手コールサインと受信ナンバーを入力してください。")
            # append_qso checks all remaining fields.
            if not messagebox.askyesno("QSO確定確認", "実際に交信が成立し、相手局と交換ナンバーを確認しましたか？\nこの内容でログへ追記します。", parent=self.log_window):
                return
            _, external = self.storage.record_and_export(self.settings, qso,
                                    frequency_hz=live.frequency_hz if live else None)
            if external:
                self._show_export_status(success=f"取込ファイル更新: {external.name}（外部ソフトでインポート）")
        except ExternalExportAfterCommit as exc:
            self._show_export_status(error=str(exc))
            messagebox.showwarning(
                "内部ログ保存済み・外部出力失敗",
                str(exc) + "\n\n交信の重複登録はしないでください。ファイル出力ボタンから再試行できます。",
                parent=self.log_window,
            )
            self.other_call_var.set("")
            self.other_nr_var.set("")
            self._refresh_log(force=True)
            self._update_worked_status()
            return
        except (LogValidationError, OSError, ValueError, sqlite3.DatabaseError) as exc:
            messagebox.showerror("ログ登録失敗", str(exc), parent=self.log_window)
            return
        self.other_call_var.set("")
        self.other_nr_var.set("")
        self._refresh_log(force=True)
        self._update_worked_status()

    def _open_folder(self):
        folder = self.storage.base_dir / "logs"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                os.startfile(str(folder))
            else:
                messagebox.showinfo("保存場所", str(folder), parent=self.log_window)
        except OSError as exc:
            messagebox.showerror("保存場所", str(exc), parent=self.log_window)

    def _on_close(self):
        if self._closing:
            return
        self._closing = True
        for handle in list(self._pending_afters):
            try:
                self.root.after_cancel(handle)
            except tk.TclError:
                pass
        self._pending_afters.clear()
        self._disconnect_radio()
        self._stop_rx()
        self._close_log_window()
        self.root.destroy()


def main():
    root = tk.Tk()
    DesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
