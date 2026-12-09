import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from cwcontest.virtual_app_adapter import GuiRadioLab,LocalPeer
from cwcontest.virtual_loop import EXPECTED
from cwcontest.virtual_stream import blocks_for

class TestAppAdapter(unittest.TestCase):
    def test_all_modes_no_hardware(self):
        with tempfile.TemporaryDirectory() as tmp, patch("cwcontest.ic7300.IC7300.open_port",side_effect=AssertionError("physical radio")):
            for (mode,scenario),expected in EXPECTED.items():
                with self.subTest(mode=mode,scenario=scenario):
                    result=GuiRadioLab(mode,scenario,Path(tmp)/(mode+"-"+scenario)).run()
                    self.assertEqual(result["status"],expected,result)
                    self.assertFalse(result["rf_enabled"])
                    self.assertFalse(result["real_log_written"])
                    self.assertEqual(result["frequency_hz"],7025000)
                    self.assertTrue(all(t["transport"]=="local-pcm-queue" for t in result["trace"]))
                    if expected=="COMPLETE":
                        self.assertEqual(result["simulated_preview"]["rcvd_nr"],"13P")
                    else:self.assertIsNone(result["simulated_preview"])
    def test_peer_rejects_bad_audio(self):
        peer=LocalPeer("RUN","normal")
        for block in blocks_for("TU"):peer.write(block)
        with self.assertRaises(ValueError):peer.respond()
    def test_stop_mid_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            cancel=Event()
            class StopLab(GuiRadioLab):
                def on_pcm_block(self,phase):
                    if phase=="TX":cancel.set()
                    super().on_pcm_block(phase)
            lab=StopLab("RUN","normal",Path(tmp)/"stop",cancel=cancel)
            result=lab.run()
            self.assertEqual(result["status"],"STOPPED",result)
            self.assertIsNone(result["simulated_preview"])
            self.assertTrue(lab.run_lock.stopped)
            self.assertEqual(lab.wire.tx,0)
    def test_gui_run_and_stop(self):
        try:root=tk.Tk()
        except tk.TclError as exc:self.skipTest(str(exc))
        from cwcontest.virtual_app_gui import VirtualContestWindow
        with tempfile.TemporaryDirectory() as tmp:
            window=VirtualContestWindow(root,Path(tmp))
            try:
                window.realtime.set(False)
                window.start_button.invoke()
                end=time.monotonic()+20
                while window.worker is not None and time.monotonic()<end:
                    root.update();time.sleep(.01)
                self.assertIsNone(window.worker)
                self.assertEqual(window.result["status"],"COMPLETE")
                self.assertGreater(len(window.tree.get_children()),3)
                self.assertIn("T1TEST",window.summary.get())
                window.mode.set("SP");window.mode_changed()
                window.scenario.set("wrong_pickup")
                window.start_button.invoke()
                end=time.monotonic()+20
                while window.worker is not None and time.monotonic()<end:
                    root.update();time.sleep(.01)
                self.assertEqual(window.result["status"],"WAIT_PICKUP")
                self.assertIsNone(window.result["simulated_preview"])
                window.realtime.set(True)
                window.start_button.invoke()
                window.stop_button.invoke()
                end=time.monotonic()+20
                while window.worker is not None and time.monotonic()<end:
                    root.update();time.sleep(.01)
                self.assertEqual(window.result["status"],"STOPPED")
                self.assertFalse(list(Path(tmp).rglob("*.sqlite*")))
            finally:
                window.close()
    def test_desktop_launcher(self):
        from cwcontest.desktop import DesktopApp
        from types import SimpleNamespace
        with patch("subprocess.Popen") as launch:
            DesktopApp._open_virtual_contest(SimpleNamespace(root=None))
            self.assertEqual(launch.call_args.args[0][-1],"--virtual-contest")
            self.assertEqual(len(launch.call_args.args),1)

if __name__=="__main__":unittest.main()
