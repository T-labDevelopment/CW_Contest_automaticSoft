"""Only offline tests. No CI-V TX and no real USB access."""
from dataclasses import replace
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from cwcontest.core import LogValidationError
from cwcontest.desktop_data import DesktopSettings, DesktopStorage
from cwcontest.usb_pilot import usb_pilot_models, usb_pilot_settings, is_usb_pilot_settings
from cwcontest.desktop import DesktopApp


class UsbPilotConfigTests(unittest.TestCase):
    def test_ic7300_and_ic705_can_use_direct_usb(self):
        for name in ("IC-7300", "IC-705"):
            with self.subTest(name=name):
                original = DesktopSettings("JA1AAA", "ALL_JA", "11M", "7",
                        radio_model=name, civ_transport="Bluetooth" if name == "IC-705" else "USB",
                        radio_state_source="MANUAL", audio_source="ANALOG_AF",
                        keying_source="USB_KEY", keying_port="COM5", manual_frequency_mhz="7.025")
                changed = usb_pilot_settings(original)
                self.assertEqual(changed.civ_transport, "USB")
                self.assertEqual(changed.radio_state_source, "CIV")
                self.assertEqual(changed.audio_source, "USB_AUDIO")
                self.assertEqual(changed.keying_source, "CIV")
                self.assertFalse(changed.keying_port)
                self.assertEqual(changed.station_callsign, "JA1AAA")
                self.assertTrue(is_usb_pilot_settings(changed))
                changed.checked()

    def test_unverified_17h_model_is_excluded(self):
        self.assertNotIn("IC-7100", usb_pilot_models())
        with self.assertRaises(LogValidationError):
            usb_pilot_settings(DesktopSettings(radio_model="IC-7100"))

    def test_other_transports_do_not_claim_usb_pilot(self):
        base = usb_pilot_settings(DesktopSettings())
        self.assertFalse(is_usb_pilot_settings(replace(base, civ_transport="Bluetooth")))
        self.assertFalse(is_usb_pilot_settings(replace(base, audio_source="ANALOG_AF")))
        self.assertFalse(is_usb_pilot_settings(replace(base, keying_source="USB_KEY")))


class UsbPilotGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = DesktopApp(self.root, DesktopStorage(Path(temp.name), year=2026))
        self.addCleanup(lambda: self.app._on_close() if self.root.winfo_exists() else None)

    def test_apply_usb_pilot_does_not_access_radio(self):
        app = self.app
        app.radio_model_var.set("IC-705")
        app.civ_transport_var.set("Bluetooth")
        app.radio_state_source_var.set("MANUAL")
        app.keying_source_var.set("USB_KEY")
        app.keying_port_var.set("COM5")
        app.audio_source_var.set("ANALOG_AF")
        with patch("cwcontest.ic7300.IC7300.open_port", side_effect=AssertionError("must not open")):
            app._apply_usb_pilot()
        self.assertEqual(app.civ_transport_var.get(), "USB")
        self.assertEqual(app.radio_state_source_var.get(), "CIV")
        self.assertEqual(app.audio_source_var.get(), "USB_AUDIO")
        self.assertEqual(app.keying_source_var.get(), "CIV")
        self.assertEqual(app.keying_port_var.get(), "")
        self.assertIn("RF送信は禁止", app.notice_var.get())

    def test_unverified_model_rejected_without_changing_connection(self):
        app = self.app
        app.radio_model_var.set("IC-7100")
        with patch("cwcontest.desktop.messagebox.showerror") as msg:
            app._apply_usb_pilot()
            msg.assert_called_once()
        self.assertEqual(app.radio_model_var.get(), "IC-7100")


if __name__ == "__main__":
    unittest.main()
