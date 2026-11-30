"""GUI S&P DeepCW receive-only pipeline, with all hardware mocked."""
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import tkinter as tk
import unittest

from cwcontest.contest_radio import classify_radio
from cwcontest.desktop import DesktopApp
from cwcontest.desktop_data import DesktopStorage
from cwcontest.receive_monitor import ReceiveUpdate


class FakeRx:
    def __init__(self, device, tone, events):
        self.device, self.tone, self.events = device, tone, events
        self.audio_sink = None
        self.started = False
        self.stopped = False
    def start(self): self.started = True
    def stop(self): self.stopped = True
    def invalidate(self): pass


class FakeLive:
    def __init__(self, cfg, events):
        self.config, self.events = cfg, events
        self.started = False
        self.stopped = False
    def start(self): self.started=True
    def stop(self): self.stopped=True
    def feed_pcm(self, value): pass
    def invalidate(self): pass


class LiveSPGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no Tk display: {exc}")
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = DesktopApp(self.root, DesktopStorage(Path(self.tmp.name)))
        self.addCleanup(self.cleanup)
        self.app.call_var.set('JA1AAA')
        self.app.nr_var.set('11M')
        self.app.start_var.set('2026-04-25 21:00')
        self.app.end_var.set('2026-04-26 21:00')
        self.app.audio_device_var.set('1')
        self.app.operation_mode_var.set('S_AND_P')
        self.app._on_save()
        self.app.radio_state = classify_radio(7_020_000, 'CW')
        self.app.verified_radio_model='IC-7300'
        base=Path(self.tmp.name)
        for attr, name in [('deepcw_python_var','python.exe'),('deepcw_decoder_var','decode_morse.py'),
                           ('deepcw_model_var','model.onnx'),('deepcw_metadata_var','model.onnx.json')]:
            p=base/name
            if name.endswith('json'):
                p.write_text(json.dumps({'sample_rate':3200,'num_classes':42}),encoding='utf-8')
            else:
                p.write_bytes(b'placeholder')
            getattr(self.app,attr).set(str(p))

    def cleanup(self):
        try:
            if self.root.winfo_exists(): self.app._on_close()
        except tk.TclError: pass

    def test_receiving_deepcw_cq_advances_only_preview(self):
        with patch('cwcontest.desktop.AudioDecodeMonitor',FakeRx), patch('cwcontest.desktop.DeepCWLiveClient',FakeLive):
            self.app._start_deepcw_live()
            self.assertIsNotNone(self.app.sp_live)
            self.assertTrue(self.app.rx_monitor.started)
            self.assertIsNotNone(self.app.rx_monitor.audio_sink)
            self.app.rx_events.put(ReceiveUpdate('CQ TEST DE JA2BBB K ',origin='DeepCW LIVE'))
            self.app._poll_rx_events()
            self.assertEqual(self.app.sp_live.session.state.name,'READY_TO_CALL')
            self.app._simulate_sp_tx()
            self.assertEqual(self.app.sp_live.session.state.name,'WAIT_PICKUP')
            self.app.rx_events.put(ReceiveUpdate('JR3CCC 5NN 10M',origin='DeepCW LIVE'))
            self.app._poll_rx_events()
            self.assertEqual(self.app.sp_live.session.state.name,'WAIT_PICKUP')
            self.assertFalse((Path(self.tmp.name)/'logs').exists())

    def test_stopping_audio_discards_candidate_and_worker(self):
        with patch('cwcontest.desktop.AudioDecodeMonitor',FakeRx), patch('cwcontest.desktop.DeepCWLiveClient',FakeLive):
            self.app._start_deepcw_live()
            client=self.app.deepcw_live
            self.app._stop_rx()
            self.assertTrue(client.stopped)
            self.assertIsNone(self.app.sp_live)
            self.assertIsNone(self.app.rx_monitor)

    def test_persist_optional_external_paths(self):
        self.app._save_deepcw_paths()
        self.app.deepcw_python_var.set('')
        self.app._load_deepcw_paths()
        self.assertTrue(self.app.deepcw_python_var.get().endswith('python.exe'))

if __name__=='__main__':unittest.main()

class LiveSPTraceGuiTests(LiveSPGuiTests):
    def test_deepcw_gui_writes_persistent_diagnostics(self):
        with patch('cwcontest.desktop.AudioDecodeMonitor', FakeRx), patch('cwcontest.desktop.DeepCWLiveClient', FakeLive):
            self.app._start_deepcw_live()
            self.assertIsNotNone(self.app.rx_trace)
            log_path = self.app.rx_trace.path
            self.app.rx_events.put(ReceiveUpdate(origin='DeepCW LIVE', event='ready'))
            self.app.rx_events.put(ReceiveUpdate('CQ TEST DE JA2BBB K ',origin='DeepCW LIVE', event='text', audio_seconds=2.0))
            self.app._poll_rx_events()
            self.app._simulate_sp_tx()
            self.app._stop_deepcw_live()
            rows = [json.loads(x) for x in log_path.read_text(encoding='utf-8').splitlines()]
            names = [x['event'] for x in rows]
            self.assertIn('rx_text', names)
            self.assertIn('sp_transition', names)
            self.assertIn('simulated_tx_button', names)
            self.assertEqual(names[-1], 'session_end')
            self.assertFalse((Path(self.tmp.name)/'logs').exists())

    def test_wav_replay_gui_runs_without_radio(self):
        def fake_replay(wav, cfg, call, nr, band, output, operator_actions):
            self.assertEqual(call, "JA1AAA")
            self.assertEqual(band, "7")
            self.assertEqual(operator_actions, (1.0, 2.0))
            return {"state":"READY_TO_CALL", "selected_calls":1,"pickups":0,
                    "errors":0,"trace":str(output)}
        self.app.replay_times_var.set("1, 2")
        with patch('cwcontest.desktop.filedialog.askopenfilename', return_value=str(Path(self.tmp.name)/'rx.wav')), \
             patch('cwcontest.desktop.replay_sp_wav', fake_replay):
            self.app._start_sp_wav_replay()
            self.app.replay_thread.join(2)
            self.app._poll_replay_results()
            self.assertIn("CQ候補=1", self.app.diagnostics_var.get())
