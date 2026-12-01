"""Search-and-pounce pilot tests: no physical radio TX or QSO persistence."""
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cwcontest.core import JST, QSO
from cwcontest.desktop_data import DesktopSettings, DesktopStorage
from cwcontest.pilot_engine import PilotRejected, simulate_qso, simulate_sp_qso
from cwcontest.qso_session import QSOStateError
from cwcontest.s_and_p import SPSession, SPState, addressed_to_me, cq_station


class SPTests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.storage = DesktopStorage(Path(t.name))
        self.settings = DesktopSettings(station_callsign="JA1AAA", sent_nr="11M",
            contest_start_jst="2026-04-25 21:00", contest_end_jst="2026-04-26 21:00",
            operation_mode="S_AND_P")
        self.standard = {"decoded_cq":"CQ TEST DE JA2BBB JA2BBB K",
                         "decoded_pickup":"JA1AAA 5NN 10M",
                         "decoded_exchange":"5NN 10M", "decoded_completion":"TU"}

    def demo(self, **overrides):
        return simulate_sp_qso(self.settings, self.storage, **(self.standard | overrides))

    def test_cq_to_completed_no_persistence(self):
        result = self.demo()
        self.assertEqual(result.selected_callsign, "JA2BBB")
        self.assertEqual(result.preview_qso.callsign, "JA2BBB")
        self.assertEqual(result.preview_qso.rcvd_nr, "10M")
        self.assertEqual(result.status, "COMPLETE")
        self.assertEqual([item.message for item in result.trace if item.direction=="TX_PLAN"],
                         ["JA1AAA", "599 11M"])
        self.assertFalse(self.storage.log_path(self.settings).exists())
        self.assertFalse(self.storage.list_records(self.settings))

    def test_cq_without_de(self):
        self.assertEqual(cq_station("CQ TEST JA2BBB JA2BBB K"), "JA2BBB")

    def test_reject_non_cq_or_ambiguous_cq(self):
        for text in ("JA2BBB 5NN 10M", "CQ DE JA2BBB JR3DDD K", "CQ DE JA2?BB K", "CQ DE JA1AAA K"):
            with self.subTest(text=text), self.assertRaises(PilotRejected):
                self.demo(decoded_cq=text)

    def test_unanswered_call_stays_waiting_no_nr_transmit(self):
        for reply in ("", "JR3DDD 5NN 10M", "JA1AA", "JA1AAA JR3DDD 5NN 10M"):
            with self.subTest(reply=reply):
                result = self.demo(decoded_pickup=reply)
                self.assertIsNone(result.preview_qso)
                self.assertEqual(result.status, "WAIT_PICKUP")
                self.assertEqual([e.message for e in result.trace if e.direction == "TX_PLAN"], ["JA1AAA"])

    def test_exact_match_not_substring(self):
        self.assertTrue(addressed_to_me("JA1AAA 5NN 10M", "JA1AAA"))
        self.assertFalse(addressed_to_me("JA1AAA/P 5NN 10M", "JA1AAA"))
        self.assertFalse(addressed_to_me("JA1AAA JR1YYY", "JA1AAA"))

    def test_missing_or_invalid_exchange_does_not_commit(self):
        for reply in ("", "5NN ?M", "5NN 100116M"):
            with self.subTest(reply=reply):
                result = self.demo(decoded_exchange=reply)
                self.assertEqual(result.status, "WAIT_EXCHANGE")
                self.assertIsNone(result.preview_qso)
                self.assertFalse(any(e.message == "599 11M" for e in result.trace))

    def test_missing_tu_after_exchange_stays_pending(self):
        for reply in ("", "JR3DDD CQ", "CQ TEST", "JR3DDD TU"):
            result=self.demo(decoded_completion=reply)
            self.assertEqual(result.status, "WAIT_TU")
            self.assertIsNone(result.preview_qso)
            self.assertFalse(self.storage.log_path(self.settings).exists())

    def test_worked_skip_and_other_band(self):
        previous = QSO(datetime(2026,4,25,21,5,tzinfo=JST),"7","CW","JA2BBB","599","11M","599","10M",True)
        self.storage.append_qso(self.settings, previous, frequency_hz=7_020_000)
        with self.assertRaises(PilotRejected):
            self.demo()
        other = replace(self.settings,band="14")
        result = simulate_sp_qso(other, self.storage,**self.standard)
        self.assertEqual(result.preview_qso.band,"14")

    def test_cannot_enter_sp_with_run_settings(self):
        with self.assertRaises(PilotRejected):
            simulate_sp_qso(replace(self.settings,operation_mode="RUN"),self.storage,**self.standard)
        with self.assertRaises(PilotRejected):
            simulate_qso(self.settings,self.storage,decoded_calls="JA2BBB",decoded_exchange="5NN 10M")

    def test_illegal_radio_profile_and_time(self):
        from cwcontest.contest_radio import classify_radio
        with self.assertRaises(PilotRejected):
            self.demo(radio=classify_radio(7_025_000,"USB"))
        with self.assertRaises(PilotRejected):
            self.demo(at_jst=datetime(2026,5,1,tzinfo=JST))

    def test_sp_state_machine_rejects_wrong_order(self):
        session=SPSession("JA1AAA","11M","7")
        with self.assertRaises(QSOStateError):
            session.call_station()
        session.hear_cq("CQ TEST JA2BBB")
        session.call_station()
        self.assertFalse(session.hear_pickup("JR1CCC"))
        self.assertEqual(session.state,SPState.WAIT_PICKUP)
        self.assertTrue(session.hear_pickup("JA1AAA 599 10M"))
        session.hear_exchange("5NN 10M")
        session.send_my_exchange()
        self.assertTrue(session.hear_completion("TU"))
        with self.assertRaises(QSOStateError):
            session.preview_qso(when_jst=datetime.now(JST),operator_confirmed=False)

    def test_setting_round_trip_and_legacy_default(self):
        self.storage.save_settings(self.settings)
        self.assertEqual(self.storage.load_settings().operation_mode,"S_AND_P")
        import json
        raw = json.loads(self.storage.settings_path.read_text(encoding="utf-8"))
        del raw["operation_mode"]
        self.storage.settings_path.write_text(json.dumps(raw),encoding="utf-8")
        self.assertEqual(self.storage.load_settings().operation_mode,"RUN")
        with self.assertRaises(ValueError):
            replace(self.settings,operation_mode="UNKNOWN").checked()


if __name__=="__main__": unittest.main()
