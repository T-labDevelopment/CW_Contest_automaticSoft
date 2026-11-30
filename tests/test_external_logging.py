"""External import snapshots: roundtrip validation without installed Windows loggers."""
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cwcontest.core import JST, LogValidationError, QSO
from cwcontest.desktop_data import DesktopStorage, DesktopSettings, ExternalExportAfterCommit
from cwcontest.external_logging import adif, ctestwin_txt


class LoggerExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = DesktopStorage(Path(self.temp.name), year=2026)
        self.s = DesktopSettings("JA1AAA", "ALL_JA", "11M", "7", external_logger="CTESTWIN")
        self.q = QSO(datetime(2026, 4, 25, 21, 10, 1, tzinfo=JST), "7", "CW",
                     "JA2BBB", "599", "11M", "599", "20M", True)

    def test_ctestwin_exact_documented_jst_txt_format(self):
        internal, dest = self.store.record_and_export(self.s, self.q, frequency_hz=7_025_000)
        self.assertTrue(internal.exists())
        self.assertTrue(dest.exists())
        self.assertEqual(dest.read_bytes(), b"2026/4/25 21:10 JA2BBB 7.025 CW 59911M 59920M\r\n")

    def test_zlog_adif_utc_and_exchange_string(self):
        s = replace(self.s, external_logger="ZLOG")
        _, dest = self.store.record_and_export(s, self.q, frequency_hz=7_025_000)
        content = dest.read_text(encoding="utf-8")
        self.assertIn("<ADIF_VER:5>3.1.8", content)
        self.assertIn("<QSO_DATE:8>20260425<TIME_ON:6>121001", content)
        self.assertIn("<BAND:3>40m", content)
        self.assertIn("<STX_STRING:3>11M<SRX_STRING:3>20M", content)
        self.assertIn("<FREQ:5>7.025", content)
        self.assertEqual(content.count("<EOR>"), 1)

    def test_preserve_completed_dupes_but_skip_incomplete(self):
        s = self.s
        self.store.append_qso(s, replace(self.q, completed=False))
        self.store.append_qso(s, self.q)
        self.store.append_qso(s, replace(self.q, time_jst=self.q.time_jst + timedelta(minutes=2)))
        records = self.store.list_records(s)
        self.assertEqual(len(records), 3)
        self.assertEqual(ctestwin_txt(records).count("JA2BBB"), 2)
        self.assertEqual(adif(records, s.station_callsign).count("<EOR>"), 2)
        dest = self.store.export_external(s)
        self.assertEqual(dest.read_text().count("JA2BBB"), 2)
        self.assertEqual(self.store.export_external(s).read_bytes(), dest.read_bytes())

    def test_legacy_csv_without_frequency_does_not_invent_dial_frequency(self):
        self.store.append_qso(self.s, self.q)
        records = self.store.list_records(self.s)
        self.assertIn("JA2BBB 7 CW", ctestwin_txt(records))
        self.assertNotIn("<FREQ:", adif(records, self.s.station_callsign))

    def test_export_failure_after_internal_commit_does_not_lose_qso(self):
        with patch("cwcontest.external_logging.atomic_export", side_effect=OSError("disk full")):
            with self.assertRaises(ExternalExportAfterCommit) as raised:
                self.store.record_and_export(self.s, self.q)
        self.assertIn("内部保存済み", str(raised.exception))
        self.assertEqual(len(self.store.list_qsos(self.s)), 1)
        # Retry export only, rather than recording QSO for a second time.
        self.store.export_external(self.s)
        self.assertEqual(len(self.store.list_qsos(self.s)), 1)

    def test_no_logger_selected_leaves_no_external_files(self):
        s = replace(self.s, external_logger="NONE")
        path, exported = self.store.record_and_export(s, self.q)
        self.assertTrue(path.exists())
        self.assertIsNone(exported)
        self.assertFalse((self.store.base_dir / "external_logs").exists())

    def test_change_target_after_prior_logs_can_export_history(self):
        self.store.append_qso(self.s, self.q)
        zlog_settings = replace(self.s, external_logger="ZLOG")
        result = self.store.export_external(zlog_settings)
        self.assertEqual(result.suffix, ".adi")
        self.assertIn("<CALL:6>JA2BBB", result.read_text())
        self.assertEqual(len(self.store.list_qsos(self.s)), 1)

    def test_bad_logger_rejected(self):
        with self.assertRaises(LogValidationError):
            replace(self.s, external_logger="FOOBAR").checked()

    def test_settings_backward_compatibility_and_roundtrip(self):
        self.assertEqual(self.store.save_settings(self.s), self.s)
        self.assertEqual(self.store.load_settings().external_logger, "CTESTWIN")
        old = replace(self.s, external_logger="NONE")
        self.store.save_settings(old)
        self.assertEqual(self.store.load_settings().external_logger, "NONE")


if __name__ == "__main__":
    unittest.main()
