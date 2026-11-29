"""Regression checks for per-session manual-fixed frequency and analog RX settings."""
from dataclasses import replace
from array import array
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cwcontest.core import JST, LogValidationError, QSO
from cwcontest.desktop_data import DesktopSettings, DesktopStorage, manual_radio_state, MANUAL_RADIO_MODEL
from cwcontest.candidate_selection import evaluate_candidates
from cwcontest.receive_monitor import input_is_clipping


class ManualModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = DesktopStorage(Path(self.tmp.name), year=2026)
        self.settings = DesktopSettings(
            "JA1AAA", "ALL_JA", "11M", "7", "2026-04-25 21:00",
            "2026-04-26 21:00", "", -1, 700, "IC-7300", "USB", "",
            "ANALOG_AF", "MANUAL", "7.025000", "CW", "USB_KEY", "COM5")
        self.clock = datetime(2026, 4, 25, 21, 20, tzinfo=JST)

    def test_analog_input_clipping_detection(self):
        self.assertTrue(input_is_clipping(array("h", [32767] * 50 + [0] * 2048)))
        self.assertFalse(input_is_clipping(array("h", [2000] * 2048)))
        self.assertFalse(input_is_clipping(array("h")))

    def test_roundtrip_with_prior_version_defaults(self):
        self.assertEqual(self.store.save_settings(self.settings), self.settings)
        self.assertEqual(self.store.load_settings(), self.settings)
        self.assertEqual(self.store.load_settings().keying_port, "COM5")
        legacy = replace(self.settings, audio_source="USB_AUDIO", radio_state_source="CIV",
                         manual_frequency_mhz="", keying_source="CIV", keying_port="")
        self.assertEqual(legacy.checked(), legacy)

    def test_exact_frequency_parsing_and_errors(self):
        self.assertEqual(manual_radio_state("7.025001", "CW").frequency_hz, 7_025_001)
        self.assertEqual(manual_radio_state("14.060", "CW-R").band, "14")
        for value in ("", "7.0250009", "1e2", "-7.02", "７.０２", "10.120", "NaN"):
            with self.subTest(value=value), self.assertRaises(LogValidationError):
                manual_radio_state(value, "CW")

    def test_manual_profile_rejects_band_mismatch_and_bad_interface(self):
        self.assertEqual(self.settings.checked(), self.settings)
        self.assertEqual(replace(self.settings, radio_model=MANUAL_RADIO_MODEL).checked().radio_model,
                         MANUAL_RADIO_MODEL)
        with self.assertRaises(LogValidationError):
            replace(self.settings, radio_model=MANUAL_RADIO_MODEL, radio_state_source="CIV").checked()
        for item in (
            replace(self.settings, band="14"),
            replace(self.settings, keying_source="CIV"),
            replace(self.settings, keying_port="COM0"),
            replace(self.settings, audio_source="BLUETOOTH_AUDIO"),
            replace(self.settings, manual_cw_mode="USB"),
            replace(self.settings, radio_state_source="BLE"),
        ):
            with self.subTest(item=item), self.assertRaises(LogValidationError):
                item.checked()
        with self.assertRaises(LogValidationError):
            replace(self.settings, radio_state_source="CIV", civ_port="COM5").checked()

    def test_worked_station_filters_by_manually_selected_band(self):
        worked = QSO(self.clock, "7", "CW", "JA2BBB", "599", "11M", "599", "20M", True)
        self.store.append_qso(self.settings, worked, frequency_hz=7_025_000)
        decision = evaluate_candidates(self.store, self.settings,
                   manual_radio_state("7.025", "CW"), ["JA2BBB", "JA3CCC"], now_jst=self.clock)
        self.assertEqual([v.eligible for v in decision], [False, True])
        another = replace(self.settings, band="14", manual_frequency_mhz="14.060")
        decision2 = evaluate_candidates(self.store, another,
                  manual_radio_state("14.060", "CW"), ["JA2BBB"], now_jst=self.clock)
        self.assertTrue(decision2[0].eligible)
        self.assertEqual(self.store.worked_count(another, "14"), 0)
        return_to_7 = evaluate_candidates(self.store, self.settings,
                  manual_radio_state("7.025", "CW"), ["JA2BBB"], now_jst=self.clock)
        self.assertFalse(return_to_7[0].eligible)

    def test_manual_144MHz_can_be_checked_without_ic7300_limitation(self):
        # This enables only receive-side shortlist logic, never a TX privilege.
        settings = replace(self.settings, band="144", manual_frequency_mhz="144.070")
        with self.assertRaises(LogValidationError):
            settings.checked()  # ALL JA does not support 144 MHz
        acag = replace(settings, contest_id="ACAG", sent_nr="100116M")
        state = manual_radio_state("144.070", "CW")
        self.assertTrue(acag.checked().radio_state_source == "MANUAL")
        choice = evaluate_candidates(self.store, acag, state, ["JA3CCC"], now_jst=self.clock)
        self.assertTrue(choice[0].eligible)


if __name__ == "__main__":
    unittest.main()
