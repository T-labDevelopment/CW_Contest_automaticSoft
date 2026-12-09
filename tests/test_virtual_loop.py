import tempfile
import unittest
from pathlib import Path
from cwcontest.virtual_loop import VirtualLab, EXPECTED
from cwcontest.virtual_peer import write_audio, exchange, read_audio

class TestVirtualLoop(unittest.TestCase):
    def test_all_scenarios(self):
        with tempfile.TemporaryDirectory() as temp:
            for (mode, scenario), expected in EXPECTED.items():
                with self.subTest(mode=mode, scenario=scenario):
                    out = Path(temp) / (mode + "-" + scenario)
                    result = VirtualLab(mode, scenario, out).run()
                    self.assertEqual(result["status"], expected, result)
                    self.assertFalse(result["rf_enabled"])
                    self.assertFalse(result["real_log_written"])
                    self.assertTrue((out / "result.json").is_file())
                    self.assertTrue(all(t["peer_returncode"] == 0 for t in result["trace"]))
                    if expected == "COMPLETE":
                        self.assertEqual(result["simulated_preview"]["callsign"], "T1TEST")
                        self.assertEqual(result["simulated_preview"]["sent_nr"], "10M")
                        self.assertEqual(result["simulated_preview"]["rcvd_nr"], "13P")
                        self.assertEqual(result["simulated_preview"]["sent_rst"], "599")
                        self.assertEqual(result["simulated_preview"]["rcvd_rst"], "599")
                    else:
                        self.assertIsNone(result["simulated_preview"])
                    if expected in ("WAIT_PICKUP","WAIT_CALL","WAIT_EXCHANGE"):
                        self.assertNotIn("TU", [t["planned_tx"] for t in result["trace"]])
                    if expected == "WAIT_PICKUP":
                        self.assertEqual(len(result["trace"]), 2)

    def test_peer_rejects_wrong_return_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            tx, rx = Path(temp)/"tx.wav", Path(temp)/"rx.wav"
            write_audio(tx, "T2TEST")
            self.assertEqual(read_audio(tx), "T2TEST")
            with self.assertRaises(ValueError):
                exchange("SP", "normal", 1, tx, rx)
            self.assertFalse(rx.exists())

    def test_output_directory_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(FileExistsError):
                VirtualLab("SP", "normal", temp)

if __name__ == "__main__":
    unittest.main()
