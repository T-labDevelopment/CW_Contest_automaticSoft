import tempfile
from pathlib import Path
import tkinter as tk
import unittest

from cwcontest.desktop import DesktopApp
from cwcontest.desktop_data import DesktopStorage
from cwcontest.radio_monitor import RadioUpdate
from cwcontest.contest_radio import classify_radio


class ManualGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no graphical display: {exc}")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = DesktopApp(self.root, DesktopStorage(Path(self.tmp.name), year=2026))
        self.addCleanup(self._clean_root)

    def _clean_root(self):
        if self.root.winfo_exists():
            self.app._on_close()

    def _configure(self):
        app = self.app
        app.call_var.set("JA1AAA")
        app.nr_var.set("11M")
        app.radio_state_source_var.set("MANUAL")
        app._on_radio_source_change()
        app.audio_source_var.set("ANALOG_AF")
        app.manual_frequency_var.set("7.025000")
        app.manual_mode_var.set("CW")
        app.keying_port_var.set("COM5")
        app._on_save()
        self.assertIsNotNone(app.settings)

    def test_manual_mode_is_not_verified_until_explicit_click(self):
        self._configure()
        app = self.app
        self.assertIsNone(app.radio_state)
        self.assertFalse(app._manual_confirmed)
        self.assertEqual(str(app.radio_connect_button.cget("state")), "disabled")
        app._confirm_manual_frequency()
        self.assertTrue(app._manual_confirmed)
        self.assertEqual(app.radio_state.frequency_hz, 7_025_000)
        self.assertIn("CI-V未確認", app.radio_ident_var.get())
        app.manual_frequency_var.set("14.060000")
        self.assertIsNone(app.radio_state)
        self.assertFalse(app._manual_confirmed)
        app._on_save()
        self.assertEqual(app.settings.band, "14")
        app._confirm_manual_frequency()
        self.assertEqual(app.radio_state.band, "14")
        app.manual_frequency_var.set("7.025000")
        app._on_save()
        app._confirm_manual_frequency()
        self.assertEqual(app.radio_state.band, "7")

    def test_settings_scrollbar_reaches_keying_and_save(self):
        self.root.geometry("690x720")
        self.root.update_idletasks()
        self.root.update()
        self.app.form_canvas.yview_moveto(1.0)
        self.root.update()
        self.assertGreater(self.app.form_canvas.yview()[0], 0.0)
        self.assertTrue(self.app.keying_source_var.get())

    def test_stale_civ_result_is_discarded_in_manual_mode(self):
        self._configure()
        self.app._confirm_manual_frequency()
        self.app.radio_events.put(RadioUpdate(classify_radio(14_060_000, "CW")))
        self.app._poll_radio_events()
        self.assertEqual(self.app.radio_state.band, "7")
        self.assertTrue(self.app.radio_events.empty())

    def test_restart_requires_confirm_even_for_saved_manual_settings(self):
        self._configure()
        self.app._confirm_manual_frequency()
        temp_path = self.app.storage.base_dir
        other = tk.Tk()
        try:
            reopened = DesktopApp(other, DesktopStorage(temp_path, year=2026))
            self.assertEqual(reopened.manual_frequency_var.get(), "7.025000")
            self.assertFalse(reopened._manual_confirmed)
            self.assertIsNone(reopened.radio_state)
            reopened._on_close()
        finally:
            try:
                if other.winfo_exists():
                    other.destroy()
            except tk.TclError:
                pass


if __name__ == "__main__":
    unittest.main()
