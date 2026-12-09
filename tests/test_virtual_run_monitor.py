import tempfile
import unittest
from pathlib import Path
from cwcontest.virtual_qualification import RadioStreamLab,VirtualWire,RunFrequencyLock
from cwcontest.ic7300 import IC7300,CIVError,FrameParser

class TestRunMonitor(unittest.TestCase):
    def test_inburst_monitor_checks_tx_state_and_latches(self):
        wire=VirtualWire()
        rig=IC7300(wire,timeout_s=.02,radio_address=0xa4)
        lock=RunFrequencyLock(rig)
        lock.start()
        lock.poll(0)
        wire.tx=1
        lock.poll(1)
        wire.frequency+=1
        with self.assertRaises(CIVError):lock.poll(1)
        wire.frequency-=1
        with self.assertRaises(CIVError):lock.poll(1)

    def test_mid_tx_and_rx_faults(self):
        for phase in ("TX","RX"):
            for fault in ("dial","disconnect","mode"):
                with self.subTest(phase=phase,fault=fault),tempfile.TemporaryDirectory() as tmp:
                    class FaultLab(RadioStreamLab):
                        def __init__(self,*args,**kw):
                            super().__init__(*args,**kw)
                            self.injected=False
                            self.seen=0
                        def on_pcm_block(self,p):
                            if p==phase and not self.injected:
                                self.seen+=1
                                if self.seen==5:
                                    self.injected=True
                                    if fault=="dial":self.wire.frequency+=1
                                    elif fault=="disconnect":self.wire.connected=False
                                    else:self.wire.mode=1
                            super().on_pcm_block(p)
                    lab=FaultLab("RUN","normal",Path(tmp)/"fault")
                    result=lab.run()
                    self.assertTrue(lab.injected)
                    self.assertTrue(lab.run_lock.stopped)
                    self.assertEqual(result["status"],"ERROR",result)
                    self.assertIsNone(result["simulated_preview"])
                    self.assertEqual(lab.wire.messages,["CQ TEST T0TEST T0TEST"])
                    commands=[FrameParser().feed(bytes.fromhex(x))[0].data for x in lab.wire.writes]
                    self.assertEqual(b"\x17\xff" in commands, phase=="TX" and fault!="disconnect")
                    if fault=="dial":self.assertEqual(lab.wire.frequency,7025001)

    def test_normal_run_checks_blocks_and_no_tune(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab=RadioStreamLab("RUN","normal",Path(tmp)/"normal")
            result=lab.run()
            self.assertEqual(result["status"],"COMPLETE",result)
            self.assertGreater(lab.poll_count,10)
            self.assertTrue(all(t["run_inburst_polls"]>0 for t in result["trace"]))
            self.assertTrue(all(t["run_locked_frequency_hz"]==7025000 for t in result["trace"]))
            self.assertEqual(lab.wire.frequency,7025000)
            self.assertEqual(lab.wire.tx,0)

if __name__=="__main__":unittest.main()
