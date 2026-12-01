"""2026 JARL exchange rules and persisted GUI integration."""
from pathlib import Path
from unittest.mock import patch
import tempfile
import tkinter as tk
import unittest

from cwcontest.contest_number import generate_sent_nr, power_letter, validate_place_code, format_sent_exchange, DEFAULT_CW_RST
from cwcontest.core import LogValidationError
from cwcontest.desktop_data import DesktopSettings, DesktopStorage
from cwcontest.desktop import DesktopApp


class ExchangeRulesTests(unittest.TestCase):
    def test_cw_rst_fixed_599_and_formatted_sent_exchange(self):
        self.assertEqual(DEFAULT_CW_RST, "599")
        self.assertEqual(format_sent_exchange("11L"), "599 11L")
        self.assertEqual(format_sent_exchange("11007M"), "599 11007M")
        with self.assertRaises(LogValidationError):
            format_sent_exchange("599 11L")

    def test_all_ja_region_from_jcc_jcg_and_ward(self):
        self.assertEqual(generate_sent_nr("ALL_JA", "7", "1104", "10"), "11L")
        self.assertEqual(generate_sent_nr("ALL_JA", "7", "11007", "100"), "11M")
        self.assertEqual(generate_sent_nr("ALL_JA", "50", "110108", "20"), "11L")

    def test_acag_city_county_and_ward(self):
        self.assertEqual(generate_sent_nr("ACAG", "7", "1104", "10"), "1104L")
        self.assertEqual(generate_sent_nr("ACAG", "7", "11007", "100"), "11007M")
        self.assertEqual(generate_sent_nr("ACAG", "50", "110108", "20"), "110108L")

    def test_power_boundary_all_ja(self):
        for watts, code in [("0.1", "P"), ("5", "P"), ("5.1", "L"), ("10", "L"), ("10.0001", "M"), ("100", "M"), ("100.1", "H")]:
            with self.subTest(watts=watts):
                self.assertEqual(power_letter(watts, "ALL_JA", "7"), code)
        self.assertEqual(power_letter("20", "ALL_JA", "50"), "L")
        self.assertEqual(power_letter("21", "ALL_JA", "50"), "M")

    def test_acag_20w_boundaries(self):
        for band in ("50", "144", "430"):
            self.assertEqual(power_letter("20", "ACAG", band), "L")
            self.assertEqual(power_letter("20.01", "ACAG", band), "M")
        self.assertEqual(power_letter("20", "ACAG", "7"), "M")

    def test_hokkaido_requires_region_override(self):
        with self.assertRaisesRegex(LogValidationError, "北海道"):
            generate_sent_nr("ALL_JA", "7", "0101", "10")
        self.assertEqual(generate_sent_nr("ALL_JA", "7", "0101", "10", "106"), "106L")
        with self.assertRaises(LogValidationError):
            generate_sent_nr("ALL_JA", "7", "0101", "10", "10")

    def test_ogasawara(self):
        self.assertEqual(generate_sent_nr("ALL_JA", "7", "10007", "100"), "48M")
        self.assertEqual(generate_sent_nr("ALL_JA", "7", "1002", "100", "48"), "48M")
        self.assertEqual(generate_sent_nr("ALL_JA", "7", "1002", "100"), "10M")
        with self.assertRaises(LogValidationError):
            generate_sent_nr("ALL_JA", "7", "1104", "10", "12")

    def test_invalid_code_and_power(self):
        for code in ("11", "110", "0011", "9901", "1100111", "11xx", ""):
            with self.subTest(code=code), self.assertRaises(LogValidationError):
                validate_place_code(code)
        for power in ("0", "-1", "nan", "Infinity", "abc", ""):
            with self.subTest(power=power), self.assertRaises(LogValidationError):
                generate_sent_nr("ALL_JA", "7", "1104", power)

    def test_settings_auto_generation_and_legacy(self):
        legacy = DesktopSettings(station_callsign="JA1AAA", sent_nr="11M").checked()
        self.assertEqual(legacy.sent_nr, "11M")
        auto = DesktopSettings(station_callsign="JA1AAA", sent_nr="", operation_place_code="1104", transmit_power_w="10").checked()
        self.assertEqual(auto.sent_nr, "11L")
        with self.assertRaisesRegex(LogValidationError, "一致"):
            DesktopSettings(station_callsign="JA1AAA", sent_nr="11M", operation_place_code="1104", transmit_power_w="10").checked()
        with self.assertRaises(LogValidationError):
            DesktopSettings(station_callsign="JA1AAA", sent_nr="11L", operation_place_code="1104").checked()

    def test_persist_and_reload(self):
        with tempfile.TemporaryDirectory() as folder:
            store = DesktopStorage(Path(folder), year=2026)
            value = DesktopSettings(station_callsign="JA1AAA", sent_nr="", operation_place_code="11007", transmit_power_w="100").checked()
            store.save_settings(value)
            loaded = store.load_settings()
            self.assertEqual(loaded.sent_nr, "11M")
            self.assertEqual(loaded.operation_place_code, "11007")
            self.assertEqual(loaded.transmit_power_w, "100")


class GenerationGuiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"GUI unavailable: {exc}")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = DesktopApp(self.root, DesktopStorage(Path(self.temp.name), year=2026))
        self.addCleanup(lambda: self.app._on_close() if self.root.winfo_exists() else None)

    def test_gui_auto_generates_on_location_power_band_and_contest(self):
        app = self.app
        app.call_var.set("JA1AAA")
        app.place_code_var.set("1104")
        app.power_w_var.set("20")
        self.assertEqual(app.nr_var.get(), "11M")
        self.assertIn("599 11M", app.nr_generation_var.get())
        app.band_var.set("50")
        self.assertEqual(app.nr_var.get(), "11L")
        app.contest_var.set("全市全郡")
        self.assertEqual(app.nr_var.get(), "1104L")
        app.band_var.set("7")
        self.assertEqual(app.nr_var.get(), "1104M")
        app._on_save()
        self.assertEqual(app.settings.sent_nr, "1104M")
        self.assertEqual(app.settings.transmit_power_w, "20")

    def test_no_stale_nr_on_invalid_input(self):
        app = self.app
        app.place_code_var.set("1104")
        app.power_w_var.set("10")
        self.assertEqual(app.nr_var.get(), "11L")
        app.power_w_var.set("garbage")
        self.assertEqual(app.nr_var.get(), "")
        self.assertIn("自動生成できません", app.nr_generation_var.get())
        app.call_var.set("JA1AAA")
        with patch("cwcontest.desktop.messagebox.showerror") as showerror:
            app._on_save()
        showerror.assert_called_once()
        self.assertIsNone(app.settings)

    def test_legacy_manual_saved_nr_is_not_overwritten(self):
        app = self.app
        app.call_var.set("JA1AAA")
        app.nr_var.set("11M")
        app._on_save()
        self.assertEqual(app.settings.sent_nr, "11M")
        self.assertEqual(app.settings.operation_place_code, "")


if __name__ == "__main__":
    unittest.main()
