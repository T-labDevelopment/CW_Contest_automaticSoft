"""Receive-only PC audio (USB Audio or analog LINE IN) CW monitor and caller hints.

This decoder is a *single-tone experiment*. Never treat its output or candidate
ranking as a verified on-air exchange or permission to transmit.
"""
from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
from pathlib import Path
import re
import sys
from queue import Queue
from threading import Event, Thread
from typing import Callable

from .audio_cw import decode_samples, decode_wav
from .audio_usb import DecimatePCM48To16
from .core import CALL_RE


@dataclass(frozen=True)
class ReceiveUpdate:
    text: str = ""
    wpm: float | None = None
    error: str = ""
    origin: str = "PC入力"
    event: str = ""
    audio_seconds: float | None = None
    level_dbfs: float | None = None


# These are hints, not certainty estimates. Avoid numbers-only, CQ and TEST.
_WORDS = re.compile(r"[A-Z0-9/]+")


def extract_callsigns(text: str) -> list[str]:
    """Return distinctive, syntactically plausible callsign *candidates* only."""
    result: list[str] = []
    for word in _WORDS.findall(text.upper()):
        if (CALL_RE.fullmatch(word)
                and sum(c.isalpha() for c in word) >= 2
                and any(c.isdigit() for c in word)
                and word not in result):
            result.append(word)
    return result


class CandidateTracker:
    """Keep observed call candidates for the current frequency+mode context."""
    def __init__(self, limit: int = 25):
        self.limit = limit
        self.counts: dict[str, int] = {}

    def clear(self):
        self.counts.clear()

    def observe(self, decoded_text: str):
        for call in extract_callsigns(decoded_text):
            self.counts[call] = min(self.counts.get(call, 0) + 1, 999)
        while len(self.counts) > self.limit:
            # Discard the oldest of the least-observed calls, not the best one.
            victim = min(self.counts, key=lambda call: self.counts[call])
            del self.counts[victim]

    def candidates(self) -> list[tuple[str, int]]:
        return sorted(self.counts.items(), key=lambda kv: (-kv[1], kv[0]))


def decode_file(path: str | Path, tone_hz: int) -> ReceiveUpdate:
    result = decode_wav(str(path), tone_hz)
    return ReceiveUpdate(result.text, result.estimated_wpm, origin="WAV")


def pcm_level_dbfs(samples: array) -> float:
    """Approximate RMS input level relative to 16-bit full scale."""
    if not samples:
        return -120.0
    mean_sq = sum((sample / 32768.0)**2 for sample in samples) / len(samples)
    return round(max(-120.0, 10.0 * math.log10(max(mean_sq, 1e-12))), 1)


def input_is_clipping(samples: array) -> bool:
    """Conservative warning when over 1% of a block is near ADC full-scale."""
    return bool(samples) and sum(abs(x) >= 32760 for x in samples) >= max(1, len(samples) // 100)


class AudioDecodeMonitor:
    """A background 8 s sliding audio window; 4 s hop, receive-only."""
    SAMPLE_RATE = 16000
    WINDOW_SECONDS = 8
    HOP_SECONDS = 4

    def __init__(self, device: int, tone_hz: int, events: Queue[ReceiveUpdate],
                 *, audio_sink: Callable[[bytes], None] | None = None):
        if device < 0:
            raise ValueError("PC音声入力デバイスを選択してください")
        if not 400 <= tone_hz <= 1100:
            raise ValueError("CWトーン周波数は400～1100Hzで指定してください")
        self.device = device
        self.tone_hz = tone_hz
        self.events = events
        self.audio_sink = audio_sink
        self.stop_event = Event()
        self.invalidate_event = Event()
        self.thread: Thread | None = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = Thread(target=self._worker, daemon=True, name="CW-PC-AUDIO-RX")
        self.thread.start()

    def stop(self):
        self.stop_event.set()

    def invalidate(self):
        """Discard the previous receive window after CAT frequency/mode changes."""
        self.invalidate_event.set()

    def _worker(self):
        try:
            import sounddevice as sd  # optional; PyInstaller bundles at build time
            window = self.SAMPLE_RATE * self.WINDOW_SECONDS
            hop = self.SAMPLE_RATE * self.HOP_SECONDS
            buf = array("h")
            level_frames = 0
            # Use raw input only; try 16 kHz first, 48 kHz if unsupported.
            # Both paths feed the decoder and optional DeepCW sink at 16 kHz.
            from contextlib import ExitStack
            with ExitStack() as stack:
                try:
                    stream = stack.enter_context(sd.RawInputStream(
                        samplerate=self.SAMPLE_RATE, device=self.device,
                        channels=1, dtype="int16", blocksize=2048))
                    converter = None
                except Exception as initial_error:
                    try:
                        stream = stack.enter_context(sd.RawInputStream(
                            samplerate=48000, device=self.device,
                            channels=1, dtype="int16", blocksize=2048))
                    except Exception as fallback_error:
                        raise RuntimeError(f"16kHz: {initial_error}; 48kHz: {fallback_error}") from fallback_error
                    converter = DecimatePCM48To16()
                    self.events.put(ReceiveUpdate(event="sample_rate_fallback",
                        origin="PC入力", error="録音デバイスは16kHz非対応のため48kHz→16kHz FIR変換中"))
                while not self.stop_event.is_set():
                    data, overflow = stream.read(2048)
                    if overflow:
                        self.events.put(ReceiveUpdate(error="音声入力オーバーフロー：候補を破棄"))
                        buf = array("h")
                        continue
                    if self.invalidate_event.is_set():
                        buf = array("h")
                        self.invalidate_event.clear()
                    if converter is not None:
                        data = converter.feed(data)
                    chunk = array("h")
                    chunk.frombytes(data)
                    if sys.byteorder != "little":
                        chunk.byteswap()
                    if input_is_clipping(chunk):
                        self.events.put(ReceiveUpdate(error="音声入力クリッピング：入力レベルを下げてください（候補破棄）"))
                        buf = array("h")
                        continue
                    level_frames += len(chunk)
                    if level_frames >= self.SAMPLE_RATE:
                        level_frames %= self.SAMPLE_RATE
                        self.events.put(ReceiveUpdate(event="audio_level", level_dbfs=pcm_level_dbfs(chunk)))
                    # Non-blocking sink: DeepCW may lag but must never stall audio I/O.
                    if self.audio_sink is not None:
                        try:
                            self.audio_sink(bytes(data))
                        except Exception as exc:
                            self.events.put(ReceiveUpdate(error=f"DeepCW音声転送失敗: {exc}"))
                            self.audio_sink = None
                    buf.extend(chunk)
                    if len(buf) < window:
                        continue
                    samples = [v / 32768.0 for v in buf[:window]]
                    del buf[:hop]
                    decoded = decode_samples(samples, self.SAMPLE_RATE, self.tone_hz)
                    self.events.put(ReceiveUpdate(decoded.text, decoded.estimated_wpm))
        except Exception as exc:
            self.events.put(ReceiveUpdate(error=f"PC音声受信停止: {exc}"))
        finally:
            self.events.put(ReceiveUpdate(error="PC音声監視を終了しました"))
