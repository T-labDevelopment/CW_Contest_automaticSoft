import tempfile
import unittest
from pathlib import Path
from cwcontest.virtual_loop import EXPECTED
from cwcontest.virtual_stream import StreamLab, blocks_for, receive, END_BLOCKS, NO_SIGNAL_BLOCKS, SILENCE, BLOCK_BYTES
from cwcontest.virtual_peer import decode_pcm_reference

class TestVirtualStream(unittest.TestCase):
    def test_boundaries(self):
        for text in ("CQ TEST T1TEST T1TEST", "599 10M", "", "TU"):
            blocks = blocks_for(text)
            iterator = iter(blocks)
            result = receive(lambda: next(iterator))
            self.assertEqual(result.blocks,len(blocks))
            self.assertEqual(result.signal_seen,bool(text))
            self.assertEqual(decode_pcm_reference(result.pcm),text)
            self.assertEqual(list(iterator),[])
        self.assertEqual(len(blocks_for("")),NO_SIGNAL_BLOCKS)

    def test_truncated_pipe_fails(self):
        with self.assertRaises(EOFError):
            receive(lambda: b"short")

    def test_all_scenarios(self):
        with tempfile.TemporaryDirectory() as temp:
            for (mode,scenario),expected in EXPECTED.items():
                with self.subTest(mode=mode,scenario=scenario):
                    result=StreamLab(mode,scenario,Path(temp)/(mode+"-"+scenario)).run()
                    self.assertEqual(result["status"],expected,result)
                    self.assertFalse(result["rf_enabled"])
                    self.assertFalse(result["real_log_written"])
                    self.assertEqual(len({x["peer_pid"] for x in result["trace"]}),1)
                    if expected=="COMPLETE":
                        self.assertEqual(result["simulated_preview"]["callsign"],"T1TEST")
                        self.assertEqual(result["simulated_preview"]["rcvd_nr"],"13P")
                    else:
                        self.assertIsNone(result["simulated_preview"])
                    if expected=="WAIT_PICKUP":
                        self.assertEqual(len(result["trace"]),2)
                    if scenario=="silence":
                        self.assertFalse(result["trace"][-1]["signal_seen"])

if __name__=="__main__":
    unittest.main()
