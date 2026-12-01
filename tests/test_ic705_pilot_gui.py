import tempfile
import tkinter as tk
from pathlib import Path
from unittest.mock import patch
import unittest

from cwcontest.desktop_data import DesktopStorage
from cwcontest.ic705_pilot_gui import IC705ReceivePilotWindow


class PilotGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f'GUI unavailable: {exc}')
        self.root.withdraw()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        with patch('cwcontest.ic705_pilot_gui.com_port_options', return_value=[
            ('COM4', 'IC-705 Serial Port A (CI-V)'), ('COM5', 'IC-705 Serial Port B')]), patch(
            'cwcontest.ic705_pilot_gui.list_devices', return_value=[(2, 'USB Audio CODEC', 2)]):
            self.pilot = IC705ReceivePilotWindow(self.root, DesktopStorage(Path(self.tmp.name)))
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        if self.pilot.window.winfo_exists():
            self.pilot.close()
        if self.root.winfo_exists():
            self.root.destroy()

    def test_without_station_configuration(self):
        self.assertEqual(self.pilot._selected_port(), 'COM4')
        self.assertEqual(self.pilot._selected_audio(), 2)
        self.assertEqual(self.pilot._tone(), 700)
        self.assertTrue(self.pilot.trace_path.exists())

    def test_port_b_is_rejected(self):
        self.pilot.port.set('COM5 : IC-705 Serial Port B')
        with self.assertRaisesRegex(ValueError, 'Port B'):
            self.pilot._selected_port()

    def test_rig_cw_pitch_is_not_forced_without_confirmation(self):
        self.pilot.use_pitch()
        self.assertEqual(self.pilot.tone.get(), '700')

    def test_trace_contains_events_and_false_rf(self):
        self.pilot._record('demo', status='rx-only')
        self.pilot.close()
        contents = self.pilot.trace_path.read_text(encoding='utf-8')
        self.assertIn('"rf_transmission": false', contents)
        self.assertIn('"demo"', contents)
        self.assertIn('"session_end"', contents)

    def test_button_in_main_desktop_without_settings(self):
        from cwcontest.desktop import DesktopApp
        root = tk.Tk(); root.withdraw()
        with patch('cwcontest.desktop.DesktopApp.open_log_window'):
            app = DesktopApp(root, DesktopStorage(Path(self.tmp.name) / 'other'))
        with patch('cwcontest.ic705_pilot_gui.com_port_options', return_value=[]), patch(
                'cwcontest.ic705_pilot_gui.list_devices', return_value=[]):
            window = app._open_ic705_receive_pilot()
        self.assertIsInstance(window, IC705ReceivePilotWindow)
        window.close()
        app._on_close()


if __name__ == '__main__':
    unittest.main()
