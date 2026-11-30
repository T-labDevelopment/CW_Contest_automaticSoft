"""Optional, fail-closed live DeepCW receiver via an *external* Python process.

The frozen Windows EXE does not bundle the model or ONNX Runtime. The worker
imports the upstream Python decoder from an explicitly selected directory.
No part of this module has a transmitter or QSO persistence API.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import json
from pathlib import Path
from queue import Empty, Full, Queue
import subprocess
import sys
from threading import Event, Thread
from typing import Callable

from .receive_monitor import ReceiveUpdate


@dataclass(frozen=True)
class DeepCWLiveConfig:
    python_exe: Path
    decoder_script: Path
    model: Path
    metadata: Path
    worker_script: Path | None = None

    def checked(self) -> "DeepCWLiveConfig":
        for label, path in (("DeepCW用Python", self.python_exe),
                            ("DeepCW公式Python例", self.decoder_script),
                            ("DeepCW ONNXモデル", self.model),
                            ("DeepCWモデル情報", self.metadata)):
            if not Path(path).is_file():
                raise ValueError(f"{label}がありません: {path}")
        if self.worker_script and not Path(self.worker_script).is_file():
            raise ValueError("DeepCW常駐ワーカーファイルがありません")
        try:
            meta = json.loads(Path(self.metadata).read_text(encoding="utf-8"))
            if (int(meta["sample_rate"]) != 3200 or
                    int(meta["num_classes"]) <= 0 or
                    int(meta.get("spectrogram_frequency_bins", 65)) != 65):
                raise ValueError("unsupported metadata")
        except (ValueError, TypeError, KeyError, OSError) as exc:
            raise ValueError("DeepCWメタデータが不正です（3,200 Hz・標準65ビンモデルが必要）") from exc
        return self


def packaged_worker_path() -> Path:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return root / "scripts" / "deepcw_stream_worker.py"


class DeepCWLiveClient:
    """One external process per receive session; non-blocking PCM submission."""

    def __init__(self, config: DeepCWLiveConfig, events: Queue[ReceiveUpdate],
                 *, popen: Callable[..., subprocess.Popen] = subprocess.Popen):
        self.config = config.checked()
        self.events = events
        self.popen = popen
        self.process: subprocess.Popen | None = None
        self._items: Queue[bytes | None | str] = Queue(maxsize=128)
        self._stop = Event()
        self._threads: list[Thread] = []
        self._ready = False

    def start(self) -> None:
        if self.process is not None:
            raise RuntimeError("DeepCWライブワーカーは起動済みです")
        worker = self.config.worker_script or packaged_worker_path()
        if not worker.is_file():
            raise ValueError(f"DeepCWライブ用ワーカーがありません: {worker}")
        command = [str(self.config.python_exe), "-u", str(worker),
                   "--decoder", str(self.config.decoder_script),
                   "--model", str(self.config.model), "--metadata", str(self.config.metadata)]
        self._stop.clear()
        self.process = self.popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        for name, target in (("writer", self._write_loop), ("reader", self._read_loop),
                             ("stderr", self._stderr_loop)):
            t = Thread(target=target, daemon=True, name="DeepCW-" + name)
            self._threads.append(t)
            t.start()

    def feed_pcm(self, pcm16le: bytes) -> None:
        if self._stop.is_set() or self.process is None:
            return
        if not pcm16le or len(pcm16le) > 65536 or len(pcm16le) % 2:
            raise ValueError("DeepCW入力PCMデータ長が不正です")
        try:
            self._items.put_nowait(bytes(pcm16le))
        except Full:
            self._discard_backlog("DeepCW推論遅延：入力キュー超過（候補破棄）")

    def finish_input(self) -> None:
        """Flush the PCM queue at EOF, without discarding unprocessed audio."""
        if self._stop.is_set() or self.process is None:
            raise RuntimeError("DeepCWワーカーが起動していません")
        try:
            self._items.put("flush", timeout=5.0)
        except Full as exc:
            raise RuntimeError("DeepCWフラッシュ要求を送信できません（入力処理遅延）") from exc

    def invalidate(self) -> None:
        if self.process is None:
            return
        self._discard_backlog("DeepCW受信条件変更：復号をリセットしました", reset=True)

    def _discard_backlog(self, message: str, *, reset: bool = True) -> None:
        while True:
            try:
                self._items.get_nowait()
            except Empty:
                break
        if reset:
            try:
                self._items.put_nowait("reset")
            except Full:
                pass
        self.events.put(ReceiveUpdate(error=message, origin="DeepCW LIVE"))

    def _write_loop(self) -> None:
        try:
            assert self.process is not None and self.process.stdin is not None
            while not self._stop.is_set():
                try:
                    item = self._items.get(timeout=0.25)
                except Empty:
                    continue
                if item is None:
                    break
                packet = ({"reset": True} if item == "reset" else
                          {"flush": True} if item == "flush" else
                          {"pcm16_b64": base64.b64encode(item).decode("ascii")})
                self.process.stdin.write(json.dumps(packet, separators=(",", ":")) + "\n")
                self.process.stdin.flush()
        except (OSError, BrokenPipeError, ValueError) as exc:
            if not self._stop.is_set():
                self.events.put(ReceiveUpdate(error="DeepCW入力停止: " + str(exc)[:160], origin="DeepCW LIVE"))

    def _read_loop(self) -> None:
        try:
            assert self.process is not None and self.process.stdout is not None
            for line in self.process.stdout:
                if self._stop.is_set():
                    break
                payload = json.loads(line)
                kind = payload.get("kind")
                if kind == "ready":
                    self._ready = True
                    self.events.put(ReceiveUpdate(origin="DeepCW LIVE", event="ready"))
                elif kind == "text":
                    text = str(payload.get("text", ""))[:2048]
                    if text:
                        self.events.put(ReceiveUpdate(text=text, origin="DeepCW LIVE",
                                                      event="text", audio_seconds=payload.get("audio_sec")))
                elif kind == "flushed":
                    self.events.put(ReceiveUpdate(origin="DeepCW LIVE", event="flushed"))
                elif kind in ("fatal", "error"):
                    self.events.put(ReceiveUpdate(error="DeepCW: " + str(payload.get("detail", ""))[:200],
                                                  origin="DeepCW LIVE"))
                elif kind == "rotated":
                    self.events.put(ReceiveUpdate(error="DeepCW連続受信120秒：受信状態をリセット", origin="DeepCW LIVE"))
        except (OSError, ValueError, TypeError) as exc:
            if not self._stop.is_set():
                self.events.put(ReceiveUpdate(error="DeepCW出力停止: " + str(exc)[:160], origin="DeepCW LIVE"))
        finally:
            if not self._stop.is_set():
                self.events.put(ReceiveUpdate(error="DeepCWワーカーが終了しました", origin="DeepCW LIVE"))

    def _stderr_loop(self) -> None:
        # Drain stderr so external numpy/onnxruntime diagnostics cannot block.
        try:
            assert self.process is not None and self.process.stderr is not None
            for _ in self.process.stderr:
                if self._stop.is_set():
                    break
        except OSError:
            pass

    def stop(self) -> None:
        self._stop.set()
        if self.process is not None:
            proc = self.process
            self.process = None
            if proc.poll() is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        self._ready = False
