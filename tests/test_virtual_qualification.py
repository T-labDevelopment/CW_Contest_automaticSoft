import tempfile
import unittest
from pathlib import Path
from cwcontest.virtual_qualification import VirtualWire, snapshot, validate_snapshot, RadioStreamLab, tournament, RunFrequencyLock
from cwcontest.ic7300 import IC7300, CIVError
from cwcontest.ic705_receive import READS

class TestVirtualQualification(unittest.TestCase):
    def setUp(self):
        self.wire=VirtualWire()
        self.rig=IC7300(self.wire,timeout_s=.02,radio_address=0xa4)

    def test_dynamic_readback_and_gate(self):
        self.assertEqual(snapshot(self.rig).frequency_hz,7025000)
        validate_snapshot(snapshot(self.rig))
        self.wire.frequency=14065000
        self.assertEqual(snapshot(self.rig).frequency_hz,14065000)
        with self.assertRaises(CIVError):validate_snapshot(snapshot(self.rig))
        self.wire.frequency=7025000
        for attr,value in (("mode",1),("tx",1),("break_in",0)):
            old=getattr(self.wire,attr);setattr(self.wire,attr,value)
            with self.assertRaises(CIVError):validate_snapshot(snapshot(self.rig))
            setattr(self.wire,attr,old)
        self.assertEqual(self.wire.messages,[])

    def test_wrong_id_disconnect_and_optional_failure(self):
        self.wire.identity=0x94
        with self.assertRaises(CIVError):snapshot(self.rig)
        self.assertEqual(len(self.wire.writes),1)
        self.wire.identity=0xa4
        self.wire.reject.add(READS["s_meter"])
        self.assertIsNone(snapshot(self.rig).s_meter_raw)
        self.wire.reject.add(READS["tx_status"])
        with self.assertRaises(CIVError):validate_snapshot(snapshot(self.rig))
        self.wire.connected=False
        with self.assertRaises(CIVError):snapshot(self.rig)

    def test_virtual_command_ack_not_finished(self):
        self.rig.transmit_once("TU",user_armed=True,radio_menu_confirmed=True)
        self.assertEqual(self.wire.messages,["TU"])
        self.assertEqual(self.rig.read_tx_status(),1)
        with self.assertRaises(CIVError):
            self.rig.transmit_once("CQ",user_armed=True,radio_menu_confirmed=True)
        self.rig.abort()
        self.assertEqual(self.rig.read_tx_status(),0)

    def test_radio_and_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            for mode in ("RUN","SP"):
                lab=RadioStreamLab(mode,"normal",Path(tmp)/mode)
                got=lab.run()
                self.assertEqual(got["status"],"COMPLETE",got)
                self.assertTrue(all(t["virtual_tx_finished"] for t in got["trace"]))
                self.assertEqual(len(lab.wire.messages),3 if mode=="RUN" else 2)

    def test_run_frequency_lock_latches_stop_on_dial_change(self):
        lock=RunFrequencyLock(self.rig)
        self.wire.frequency=7028000
        self.assertEqual(lock.start().frequency_hz,7028000)
        self.assertEqual(lock.check().frequency_hz,7028000)
        self.wire.frequency=7028001
        with self.assertRaises(CIVError):lock.check()
        self.assertTrue(lock.stopped)
        self.wire.frequency=7028000
        with self.assertRaises(CIVError):lock.check()
        with self.assertRaises(CIVError):lock.start()
        self.assertEqual(self.wire.messages,[])
        self.assertEqual(RunFrequencyLock(self.rig).start().frequency_hz,7028000)

    def test_run_frequency_lock_latches_stop_on_read_failure(self):
        lock=RunFrequencyLock(self.rig)
        lock.start()
        self.wire.connected=False
        with self.assertRaises(CIVError):lock.check()
        self.wire.connected=True
        with self.assertRaises(CIVError):lock.check()
        self.assertTrue(lock.stopped)

    def test_run_dial_change_does_not_send_next_message(self):
        class ChangedDial(RadioStreamLab):
            def turn(self,step,tx=None):
                if step==1:self.wire.frequency+=100
                return super().turn(step,tx)
        with tempfile.TemporaryDirectory() as tmp:
            lab=ChangedDial("RUN","normal",Path(tmp)/"test")
            got=lab.run()
            self.assertEqual(got["status"],"ERROR",got)
            self.assertIsNone(got["simulated_preview"])
            self.assertEqual(lab.wire.messages,["CQ TEST T0TEST T0TEST"])
            self.assertTrue(lab.run_lock.stopped)
            self.assertEqual(lab.wire.frequency,7025100) # no automatic retune

    def test_virtual_rig_rejects_tune_commands(self):
        from cwcontest.ic7300 import make_frame,FrameParser
        self.wire.write(make_frame(bytes.fromhex("05 00 00 30 07 00"),destination=0xa4))
        frames=FrameParser().feed(bytes(self.wire.pending))
        self.assertEqual(frames[-1].data,b"\xfa")
        self.assertEqual(self.wire.frequency,7025000)

    def test_tournament(self):
        with tempfile.TemporaryDirectory() as tmp:
            got=tournament(Path(tmp)/"test",2)
            self.assertEqual(got["counts"],{"COMPLETE":5,"DUPLICATE":5,"HOLD":2,"WRONG":0})

if __name__=="__main__":
    unittest.main()
