"""Receive-only timestamped DeepCW/S&P trace and WAV replay utilities.

Neither module opens a radio COM port, keys a transmitter or writes a QSO.
Playback timestamps are *test source positions*; end-to-end latency is
measurable only against separately annotated ground-truth events.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from queue import Empty, Queue
import time
from typing import Callable
import wave

from .deepcw_live import DeepCWLiveClient, DeepCWLiveConfig
from .receive_monitor import ReceiveUpdate
from .sp_live import SPLiveCoordinator


class RxTrace:
    """Flush-after-each-event JSONL to preserve diagnostics after GUI failure."""

    def __init__(self, path: str | Path, *, clock: Callable[[], float] = time.monotonic):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self.path.open("x", encoding="utf-8")
        self._clock = clock
        self._started = self._clock()
        self.events = 0
        self.counts: dict[str, int] = {}
        self.record("session_start", protocol="deepcw-live-v0.13", rf_tx_enabled=False)

    def record(self, event: str, **fields) -> None:
        if self._handle.closed:
            return
        entry = {
            "event": event,
            "utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "elapsed_s": round(max(0.0, self._clock() - self._started), 3),
            **fields,
        }
        self._handle.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
        self._handle.flush()
        self.events += 1
        self.counts[event] = self.counts.get(event, 0) + 1

    def close(self) -> None:
        if not self._handle.closed:
            self.record("session_end", event_counts=self.counts.copy())
            self._handle.close()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def checked_pcm_wav(path: str | Path) -> tuple[int, int]:
    """Require the exact PCM stream understood by the current live receiver."""
    try:
        with wave.open(str(path), "rb") as source:
            props = (source.getframerate(), source.getnchannels(), source.getsampwidth(),
                     source.getcomptype(), source.getnframes())
    except (wave.Error, OSError) as exc:
        raise ValueError(f"WAVを読み込めません: {exc}") from exc
    rate, channels, width, compression, frames = props
    if (rate, channels, width, compression) != (16000, 1, 2, "NONE"):
        raise ValueError("WAVは16,000 Hz・モノラル・16bit PCM形式に変換してください")
    if frames < 1:
        raise ValueError("WAVが空です")
    return rate, frames


def replay_sp_wav(
    wav_path: str | Path,
    config: DeepCWLiveConfig,
    my_call: str,
    my_nr: str,
    band: str,
    output_path: str | Path,
    *,
    operator_actions: tuple[float, ...] = (),
    worked: Callable[[str], bool] | None = None,
    realtime: bool = True,
    client_factory: Callable[[DeepCWLiveConfig, Queue], DeepCWLiveClient] = DeepCWLiveClient,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Run a receive-only recording through the SAME DeepCW worker as USB audio.

    `operator_actions` are timestamps in the WAV for intentional *preview-only*
    button presses; they never emit CW or commit logs. Without annotations of
    when the RF signal ended, elapsed timestamps are not decoding latency.
    """
    rate, frames = checked_pcm_wav(wav_path)
    actions = tuple(operator_actions)
    if any(not isinstance(t, (int, float)) or not 0 <= t <= frames / rate
           for t in actions) or tuple(sorted(actions)) != actions:
        raise ValueError("模擬送信操作はWAV内の昇順時刻（秒）で指定してください")
    events: Queue[ReceiveUpdate] = Queue()
    sp = SPLiveCoordinator(my_call, my_nr, band, worked=worked)
    client = client_factory(config, events)
    replay_start = clock()
    action_index = 0
    last_state = sp.session.state.name
    flush_done = False
    latest_position = 0.0
    counts = {"fragments": 0, "errors": 0, "selected_calls": 0, "pickups": 0, "completed_previews": 0}

    with RxTrace(output_path, clock=clock) as trace:
        trace.record("replay_source", file=str(Path(wav_path).name), duration_s=round(frames / rate, 3),
                     sample_rate=rate, simulated_transmissions=True)

        def drain() -> None:
            nonlocal flush_done, last_state
            while True:
                try:
                    item = events.get_nowait()
                except Empty:
                    break
                if item.origin != "DeepCW LIVE":
                    continue
                if item.error:
                    counts["errors"] += 1
                    trace.record("decoder_error", message=item.error, source_s=round(latest_position, 3))
                    sp.reset("復号エラー")
                    continue
                if item.event == "flushed":
                    flush_done = True
                    trace.record("decoder_flushed", source_s=round(latest_position, 3))
                    continue
                if item.event == "ready":
                    trace.record("decoder_ready")
                    continue
                if item.text:
                    counts["fragments"] += 1
                    status = sp.observe(item.text)
                    trace.record("rx_text", text=item.text, source_s=round(latest_position, 3),
                                 decoded_audio_s=item.audio_seconds, state=status.state,
                                 station=status.station)
                    if status.state != last_state:
                        trace.record("sp_transition", from_state=last_state, to_state=status.state,
                                     station=status.station, source_s=round(latest_position, 3))
                        if status.state == "READY_TO_CALL": counts["selected_calls"] += 1
                        if last_state == "WAIT_PICKUP" and status.state in ("WAIT_EXCHANGE", "READY_TO_SEND_EXCHANGE", "WAIT_TU", "READY_TO_LOG"):
                            counts["pickups"] += 1
                        if status.state == "READY_TO_LOG": counts["completed_previews"] += 1
                        last_state = status.state

        try:
            client.start()
            with wave.open(str(wav_path), "rb") as source:
                done_frames = 0
                while True:
                    block = source.readframes(2048)
                    if not block:
                        break
                    done_frames += len(block) // 2
                    latest_position = done_frames / rate
                    if realtime:
                        # Pacing must not outrun the slow model. Replay may lag
                        # wall-clock but must NEVER skip input samples silently.
                        remaining = latest_position - (clock() - replay_start)
                        if remaining > 0:
                            sleep(remaining)
                    drain()
                    while action_index < len(actions) and latest_position >= actions[action_index]:
                        at = actions[action_index]
                        status = sp.simulate_tx_step()
                        trace.record("simulated_tx_button", source_s=at,
                                     preview=status.tx_preview, state=status.state)
                        last_state = status.state
                        action_index += 1
                    client.feed_pcm(block)
                    drain()
            # End-of-file is a synchronized drain marker handled after all PCM.
            client.finish_input()
            deadline = clock() + 15.0
            while not flush_done and clock() < deadline:
                drain()
                if not flush_done:
                    sleep(0.03)
            drain()
            if not flush_done:
                trace.record("warning", message="DeepCW処理の完了確認がタイムアウトしました")
        finally:
            client.stop()
        trace.record("replay_summary", state=sp.session.state.name,
                     station=sp.session.their_call, **counts)

    return {"trace": str(output_path), "state": sp.session.state.name,
            "station": sp.session.their_call, "flushed": flush_done, **counts}
