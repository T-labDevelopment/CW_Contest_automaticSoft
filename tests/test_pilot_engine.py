from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cwcontest.core import JST, QSO
from cwcontest.contest_radio import classify_radio
from cwcontest.desktop_data import DesktopSettings, DesktopStorage
from cwcontest.pilot_engine import PilotRejected, simulate_qso, simulation_radio_for_band


class PilotEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.storage = DesktopStorage(Path(self.temp.name))
        self.settings = DesktopSettings(station_callsign="JA1AAA", contest_id="ALL_JA",
            sent_nr="11M", band="7", contest_start_jst="2026-04-25 21:00",
            contest_end_jst="2026-04-26 21:00")

    def run_qso(self, **kw):
        args={"decoded_calls":"JR1XYZ JA2BBB", "decoded_exchange":"5NN 10M"}
        args.update(kw)
        return simulate_qso(self.settings, self.storage, **args)

    def test_complete_mock_exchange_and_no_storage(self):
        out=self.run_qso()
        self.assertEqual(out.selected_callsign,"JA2BBB")  # alphabetical tie break
        self.assertEqual(out.preview_qso.rcvd_nr,"10M")
        self.assertTrue(out.preview_qso.completed)
        self.assertEqual([x.direction for x in out.trace].count("TX_PLAN"),3)
        self.assertFalse(self.storage.log_path(self.settings).exists())
        self.assertFalse(self.storage.list_records(self.settings))  # no QSO records created

    def test_skip_worked_station_select_remaining(self):
        # A completed past QSO can be in a *different band* and should not disqualify this band.
        previous=QSO(datetime(2026,4,25,21,10,tzinfo=JST),"7","CW","JA2BBB","599","11M","599","10M",True)
        self.storage.append_qso(self.settings, previous, frequency_hz=7_020_000)
        out=self.run_qso()
        self.assertEqual(out.selected_callsign,"JR1XYZ")
        self.assertTrue(any("交信済み" in x.message for x in out.trace))

    def test_other_band_can_work_again(self):
        previous=QSO(datetime(2026,4,25,21,10,tzinfo=JST),"7","CW","JA2BBB","599","11M","599","10M",True)
        self.storage.append_qso(self.settings, previous, frequency_hz=7_020_000)
        other=replace(self.settings, band="14")
        out=simulate_qso(other,self.storage,decoded_calls="JA2BBB",decoded_exchange="5NN 10M")
        self.assertEqual(out.selected_callsign,"JA2BBB")
        self.assertEqual(out.radio.band,"14")

    def test_reject_unconfirmed_exchange(self):
        with self.assertRaises(PilotRejected):
            self.run_qso(decoded_exchange="5NN ?M")

    def test_refuse_wrong_mode(self):
        with self.assertRaises(PilotRejected):
            self.run_qso(radio=classify_radio(7_020_000,"USB"))

    def test_refuse_contest_outside_window(self):
        with self.assertRaises(PilotRejected):
            self.run_qso(at_jst=datetime(2026,4,27,tzinfo=JST))

    def test_refuse_missing_contest_window(self):
        with self.assertRaises(PilotRejected):
            simulate_qso(replace(self.settings, contest_start_jst="",contest_end_jst=""),
                 self.storage,decoded_calls="JR1XYZ",decoded_exchange="5NN 10M")

    def test_refuse_non_usb_pilot(self):
        with self.assertRaises(PilotRejected):
            simulate_qso(replace(self.settings,audio_source="ANALOG_AF"),
                 self.storage,decoded_calls="JR1XYZ",decoded_exchange="5NN 10M")

    def test_radio_selection_current_band(self):
        out=self.run_qso(radio=simulation_radio_for_band("14"))
        self.assertEqual(out.radio.band,"14")
        self.assertEqual(out.preview_qso.band,"14")

    def test_no_valid_caller(self):
        with self.assertRaises(PilotRejected):
            simulate_qso(self.settings,self.storage,decoded_calls="???",decoded_exchange="5NN 10M")

if __name__=="__main__":unittest.main()
