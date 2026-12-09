import unittest
from cwcontest.virtual_contest_recovery import normalize_exchange, Lane, select, run_scenario, run_sp
from cwcontest.qso_session import QSOStateError

class TestVirtualContestRecovery(unittest.TestCase):
    def test_cut_numbers_context(self):
        for raw,want in [("5NN 1NP","599 19P"),("599 AT M","599 10M"),
                         ("59N 13P","599 13P"),("5N9 101P","599 101P")]:
            self.assertEqual(normalize_exchange(raw),want)
        self.assertEqual(normalize_exchange("5NN ATTA M","ACAG"),"599 1001M")
        for bad in ("5NN 13","5NN 13?P","T1TEST 5NN 13P","5NN 13P 14M","5NN 00P","579 13P","5NN 13X"):
            with self.assertRaises(QSOStateError):normalize_exchange(bad)

    def test_candidate_no_guess(self):
        a=Lane(650,.5,"T1TEST T1TEST",1)
        b=Lane(950,.3,"T2TEST",1)
        self.assertEqual(select([a,b],[a,b])[0],"T1TEST")
        self.assertEqual(select([a,b],[a,b],worked=("T1TEST",))[0],"T2TEST")
        self.assertIsNone(select([a],[Lane(650,.5,"T1TES?",1)]))
        self.assertIsNone(select([a],[Lane(650,.5,"T1TEST",2)]))
        self.assertIsNone(select([a,Lane(950,.3,"T1TEST",1)],[a,b]))
        self.assertIsNone(select([a,Lane(700,.3,"T2TEST",1)],[a,Lane(700,.3,"T2TEST",1)]))

    def test_audio_scenarios(self):
        for name in ("normal","worked","retry","wrong_lane","wrong_call","conflict","epoch","silence"):
            with self.subTest(name=name):
                r=run_scenario(name)
                self.assertEqual(r["status"],"ABORT" if name in ("conflict","epoch","silence") else "COMPLETE")
                if r["status"]=="ABORT":
                    self.assertIsNone(r["preview"])
                    self.assertNotIn("TU",r["tx"])
        self.assertEqual(run_sp()["status"],"COMPLETE")

if __name__=="__main__":unittest.main()
