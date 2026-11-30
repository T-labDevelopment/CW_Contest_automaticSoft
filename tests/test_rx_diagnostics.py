"""S&P WAV replay: time-stamped diagnostics, no RF or contest log output."""
from __future__ import annotations

import json
from pathlib import Path
from queue import Queue
import tempfile
import unittest
import wave

from cwcontest.receive_monitor import ReceiveUpdate
from cwcontest.rx_diagnostics import RxTrace, checked_pcm_wav, replay_sp_wav


class SimulatedDeepCW:
    def __init__(self, _config, events: Queue):
        self.events = events
        self.count = 0
        self.stopped = False

    def start(self):
        self.events.put(ReceiveUpdate(origin="DeepCW LIVE", event="ready"))

    def feed_pcm(self, _chunk):
        self.count += 1
        at = {
            4: "CQ TEST DE JA2BBB K ",
            12: "JA1AAA 5NN 10M ",
            19: "TU ",
        }
        if self.count in at:
            self.events.put(ReceiveUpdate(text=at[self.count], origin="DeepCW LIVE",
                                          event="text", audio_seconds=round(self.count * 2048 / 16000, 3)))

    def finish_input(self):
        self.events.put(ReceiveUpdate(origin="DeepCW LIVE", event="flushed"))

    def stop(self):
        self.stopped = True


def make_wav(path: Path, *, rate=16000, channels=1, width=2, frames=2048*22):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(b"\x00" * (frames * channels * width))


class ReceiveDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.wav = self.root / "input.wav"
        make_wav(self.wav)

    def test_checked_replay_wav_format(self):
        self.assertEqual(checked_pcm_wav(self.wav), (16000, 2048*22))
        for params in (dict(rate=48000), dict(channels=2), dict(width=1), dict(frames=0)):
            make_wav(self.wav, **params)
            with self.subTest(params=params), self.assertRaises(ValueError):
                checked_pcm_wav(self.wav)
        with self.assertRaises(ValueError):
            checked_pcm_wav(self.root / "missing.wav")

    def test_trace_is_append_only_and_closed(self):
        path = self.root / "logs" / "trace.jsonl"
        with RxTrace(path) as trace:
            trace.record("rx_text", text="CQ JA2BBB K")
            self.assertEqual(trace.counts["rx_text"], 1)
        records = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([p["event"] for p in records],
                         ["session_start", "rx_text", "session_end"])
        self.assertEqual(records[-1]["event_counts"]["rx_text"], 1)
        self.assertFalse(any(p.get("rf_tx_enabled") for p in records))
        with self.assertRaises(FileExistsError):
            RxTrace(path)

    def test_full_sp_replay_without_rf_and_without_log(self):
        path = self.root / "trace.jsonl"
        instance = []
        def factory(config, events):
            c = SimulatedDeepCW(config, events)
            instance.append(c)
            return c
        result = replay_sp_wav(self.wav, object(), "JA1AAA", "11M", "7", path,
                               operator_actions=(0.9, 1.8),
                               realtime=False, client_factory=factory)
        self.assertEqual(result["state"], "READY_TO_LOG", result)
        self.assertEqual(result["selected_calls"], 1)
        self.assertEqual(result["pickups"], 1)
        self.assertEqual(result["completed_previews"], 1)
        self.assertTrue(result["flushed"])
        self.assertTrue(instance[0].stopped)
        self.assertFalse((self.root / "logs").exists())
        records = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        states = [p["to_state"] for p in records if p["event"] == "sp_transition"]
        self.assertEqual(states, ["READY_TO_CALL", "READY_TO_SEND_EXCHANGE", "READY_TO_LOG"])
        self.assertEqual(sum(p["event"] == "simulated_tx_button" for p in records), 2)
        self.assertTrue(all("utc" in p and "elapsed_s" in p for p in records))

    def test_no_operator_action_means_no_pickup(self):
        result = replay_sp_wav(self.wav, object(), "JA1AAA", "11M", "7", self.root / "r.jsonl",
                               realtime=False, client_factory=SimulatedDeepCW)
        self.assertEqual(result["state"], "READY_TO_CALL")
        self.assertEqual(result["pickups"], 0)
        self.assertEqual(result["completed_previews"], 0)

    def test_invalid_schedule_cannot_start_replay(self):
        for invalid in ((-1,), (1, .5), (100,), (float('nan'),)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                replay_sp_wav(self.wav, object(), "JA1AAA", "11M", "7", self.root / "x.jsonl",
                              operator_actions=invalid, realtime=False, client_factory=SimulatedDeepCW)
        self.assertFalse((self.root / "x.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
