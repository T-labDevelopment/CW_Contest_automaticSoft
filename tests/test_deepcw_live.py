"""External DeepCW subprocess protocol tests with a harmless fake decoder."""
from pathlib import Path
from queue import Queue, Empty
import json
import sys
from tempfile import TemporaryDirectory
import time
import unittest

from cwcontest.deepcw_live import DeepCWLiveClient, DeepCWLiveConfig, packaged_worker_path


class DeepCWLiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.model = base / "model.onnx"
        self.model.write_bytes(b"TEST")
        self.decoder = base / "decode_morse.py"
        self.decoder.write_text("# stub", encoding="utf-8")
        self.meta = base / "model.onnx.json"
        self.meta.write_text(json.dumps({"sample_rate":3200,"num_classes":42}),encoding="utf-8")
        self.worker = base / "fake_worker.py"
        self.worker.write_text('''import json,sys
print(json.dumps({"kind":"ready"}),flush=True)
for line in sys.stdin:
 x=json.loads(line)
 if x.get("reset"):
  print(json.dumps({"kind":"reset"}),flush=True)
 elif x.get("flush"):
  print(json.dumps({"kind":"flushed"}),flush=True)
 elif x.get("pcm16_b64"):
  print(json.dumps({"kind":"text","text":"CQ TEST DE JA2BBB K "}),flush=True)
''', encoding="utf-8")
        self.cfg = DeepCWLiveConfig(Path(sys.executable),self.decoder,self.model,self.meta,self.worker)

    def test_worker_path_is_real_source_file(self):
        self.assertTrue(packaged_worker_path().is_file())

    def test_checked_rejects_wrong_sample_rate(self):
        self.meta.write_text(json.dumps({"sample_rate":16000,"num_classes":42}),encoding="utf-8")
        with self.assertRaises(ValueError):
            self.cfg.checked()

    def test_client_streaming_events_without_onnx(self):
        events = Queue()
        client=DeepCWLiveClient(self.cfg,events)
        self.addCleanup(client.stop)
        client.start()
        client.feed_pcm(b"\x00\x00"*1024)
        seen=[]
        deadline=time.monotonic()+4
        while time.monotonic()<deadline:
            try:
                e=events.get(timeout=0.1)
            except Empty:
                continue
            seen.append(e)
            if e.text:
                break
        self.assertTrue(any(e.origin=="DeepCW LIVE" and "JA2BBB" in e.text for e in seen), seen)

    def test_flush_receives_completion_marker(self):
        events = Queue()
        client = DeepCWLiveClient(self.cfg, events)
        self.addCleanup(client.stop)
        client.start()
        client.feed_pcm(b"\x00\x00" * 1024)
        client.finish_input()
        seen = []
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            try:
                event = events.get(timeout=0.1)
            except Empty:
                continue
            seen.append(event)
            if event.event == "flushed":
                break
        self.assertTrue(any(event.event == "flushed" for event in seen), seen)

    def test_invalid_pcm_cannot_be_submitted(self):
        client=DeepCWLiveClient(self.cfg,Queue())
        client.start()
        self.addCleanup(client.stop)
        with self.assertRaises(ValueError):
            client.feed_pcm(b"\x00")
        self.assertFalse(client._stop.is_set())


if __name__ == "__main__": unittest.main()

class RealWorkerProtocolTests(unittest.TestCase):
    @unittest.skipUnless(__import__('importlib').util.find_spec('numpy'), 'optional NumPy not installed')
    def test_worker_decimates_audio_and_stitches_with_fake_upstream(self):
        import base64,subprocess
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            upstream=base/'fake_upstream.py'
            upstream.write_text('''import json
class PosteriorStitcher: pass
class Decoder:
 def __init__(self,model,metadata): self.stitcher=PosteriorStitcher();self.transcript=""
 def step(self,audio,end_sample):
  assert len(audio)>=end_sample
  return "CQ TEST DE JA2BBB K " if end_sample==6400 else ""
def load_metadata(path):return json.loads(path.read_text(encoding="utf-8"))
''',encoding='utf-8')
            meta=base/'model.onnx.json'
            meta.write_text(json.dumps({"sample_rate":3200}),encoding='utf-8')
            model=base/'model.onnx';model.write_bytes(b'fake')
            import base64 as b64
            frame=b'\x00\x00'*2048
            lines=(json.dumps({'pcm16_b64':b64.b64encode(frame).decode('ascii')})+'\n')*20
            proc=subprocess.run([sys.executable,'-u',str(packaged_worker_path()),
                 '--decoder',str(upstream),'--model',str(model),'--metadata',str(meta)],
                 input=lines,text=True,capture_output=True,timeout=10)
            self.assertEqual(proc.returncode,0,proc.stderr)
            packets=[json.loads(line) for line in proc.stdout.splitlines()]
            self.assertEqual(packets[0]['kind'],'ready')
            self.assertTrue(any(pkt.get('kind')=='text' and 'JA2BBB' in pkt.get('text','') for pkt in packets),packets)
