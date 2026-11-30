"""Streaming S&P tests; no radio, serial, audio device or QSO writes."""
from pathlib import Path
import tempfile
import unittest

from cwcontest.sp_live import SPLiveCoordinator
from cwcontest.s_and_p import SPState
from cwcontest.desktop_data import DesktopStorage, DesktopSettings


class LiveSPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = DesktopStorage(Path(self.tmp.name))
        self.sp = SPLiveCoordinator("JA1AAA", "11M", "7")

    def test_stream_chunks_require_cq_end(self):
        self.assertEqual(self.sp.observe("CQ TEST DE JA2").state, "IDLE")
        self.assertEqual(self.sp.observe("BBB JA2BBB").state, "IDLE")
        result = self.sp.observe(" K ")
        self.assertEqual(result.state, "READY_TO_CALL")
        self.assertEqual(result.station, "JA2BBB")
        self.assertEqual(self.sp.session.state, SPState.READY_TO_CALL)

    def test_complete_s_and_p_rehearsal_from_live_fragments(self):
        self.sp.observe("CQ TEST DE JA2BBB JA2BBB K ")
        self.assertEqual(self.sp.simulate_tx_step().tx_preview, "JA1AAA")
        self.assertEqual(self.sp.observe("JA1A").state, "WAIT_PICKUP")
        self.assertEqual(self.sp.observe("AA 5NN").state, "WAIT_EXCHANGE")
        self.assertEqual(self.sp.observe(" 10M").state, "READY_TO_SEND_EXCHANGE")
        self.assertEqual(self.sp.simulate_tx_step().tx_preview, "5NN 11M")
        self.assertEqual(self.sp.observe("T").state, "WAIT_TU")
        self.assertEqual(self.sp.observe("U ").state, "READY_TO_LOG")
        self.assertFalse((self.storage.base_dir / "logs").exists())

    def test_other_station_not_selected(self):
        self.sp.observe("CQ TEST DE JA2BBB K ")
        self.sp.simulate_tx_step()
        self.assertEqual(self.sp.observe("JR3CCC 5NN 11M").state, "WAIT_PICKUP")
        self.assertEqual(self.sp.simulate_tx_step().tx_preview, "")
        self.assertIsNone(self.sp.session.their_exchange)

    def test_ambiguous_cq_must_not_pick_anyone(self):
        self.assertEqual(self.sp.observe("CQ TEST DE JA2BBB JR3CCC K ").state, "IDLE")
        self.assertIsNone(self.sp.session.their_call)

    def test_previously_worked_suppressed(self):
        sp = SPLiveCoordinator("JA1AAA", "11M", "7", worked=lambda call: call=="JA2BBB")
        self.assertEqual(sp.observe("CQ TEST DE JA2BBB K ").state, "IDLE")
        self.assertEqual(sp.observe("CQ TEST DE JR3CCC K ").state, "READY_TO_CALL")
        self.assertEqual(sp.session.their_call,"JR3CCC")

    def test_imperfect_exchange_no_auto_completion(self):
        self.sp.observe("CQ TEST DE JA2BBB K ")
        self.sp.simulate_tx_step()
        self.assertEqual(self.sp.observe("JA1AAA 5NN ?M").state, "WAIT_EXCHANGE")
        self.assertEqual(self.sp.simulate_tx_step().tx_preview, "")
        self.assertEqual(self.sp.session.state, SPState.WAIT_EXCHANGE)

    def test_missing_tu_holds(self):
        self.sp.observe("CQ TEST DE JA2BBB K ")
        self.sp.simulate_tx_step()
        self.sp.observe("JA1AAA 5NN 10M")
        self.sp.simulate_tx_step()
        self.assertEqual(self.sp.observe("JR3CCC CQ").state, "WAIT_TU")

    def test_reset_on_band_change(self):
        self.sp.observe("CQ TEST DE JA2BBB K ")
        self.assertEqual(self.sp.reset("バンド変更").state, "ABORTED")
        self.assertEqual(self.sp.observe("JA1AAA 5NN 10M").state, "ABORTED")

    def test_gap_does_not_join_unrelated_calls(self):
        self.sp.observe("CQ DE JA2")
        self.sp.gap()
        self.assertEqual(self.sp.observe("BBB K ").state, "IDLE")

    def test_no_log_or_serial_side_effects(self):
        sp = self.sp
        sp.observe("CQ TEST DE JA2BBB K ")
        sp.simulate_tx_step()
        sp.observe("JA1AAA 5NN 10M")
        sp.simulate_tx_step()
        sp.observe("TU ")
        self.assertFalse((self.storage.base_dir / "logs").exists())

if __name__ == "__main__": unittest.main()
