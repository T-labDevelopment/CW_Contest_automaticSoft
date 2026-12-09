"""Real DeepCW model in the virtual IC-705 round trip; no real RF/log I/O.

The PCM burst is collected by the existing virtual transport, then fed to
the existing worker in chunks. The worker remains alive for one QSO.
Goertzel is recorded for comparison only; never used as a fallback.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
from queue import Queue, Empty
import subprocess
import sys
from threading import Thread
import time
import wave

from .virtual_qualification import RadioStreamLab
from .virtual_loop import EXPECTED

class Worker:
    def __init__(self, upstream, stderr_path):
        self.upstream=Path(upstream).resolve()
        self.stderr_path=stderr_path
        self.events=Queue()
        self.proc=None
        self.thread=None
        self.stderr=None

    def __enter__(self):
        worker=Path(__file__).resolve().parents[2]/"scripts/deepcw_stream_worker.py"
        self.stderr=self.stderr_path.open("wb")
        try:
            self.proc=subprocess.Popen(
                [sys.executable,"-u",str(worker),"--decoder",
                 str(self.upstream/"examples/python/decode_morse.py"),
                 "--model",str(self.upstream/"model.onnx"),
                 "--metadata",str(self.upstream/"model.onnx.json")],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.stderr,
                text=True,encoding="utf-8",bufsize=1)
            self.thread=Thread(target=self._reader,daemon=True)
            self.thread.start()
            self._until("ready",timeout=60)
            return self
        except Exception:
            self.close()
            raise

    def _reader(self):
        try:
            for line in self.proc.stdout:
                self.events.put(json.loads(line))
        except Exception as exc:
            self.events.put({"kind":"fatal","detail":str(exc)})
        finally:
            self.events.put({"kind":"eof"})

    def _until(self,kind,timeout=30):
        end=time.monotonic()+timeout
        text=[]
        while True:
            left=end-time.monotonic()
            if left<=0:raise TimeoutError("DeepCW worker timeout: "+kind)
            try: msg=self.events.get(timeout=left)
            except Empty as exc:raise TimeoutError("DeepCW worker timeout: "+kind) from exc
            typ=msg.get("kind")
            if typ in {"fatal","error","eof","rotated"}:
                raise RuntimeError("DeepCW worker: "+str(msg))
            if typ=="text":text.append(msg["text"])
            if typ==kind:return "".join(text)

    def send(self,obj):
        self.proc.stdin.write(json.dumps(obj,separators=(",",":"))+"\n")
        self.proc.stdin.flush()

    def decode(self,path):
        with wave.open(str(path),"rb") as f:
            if (f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getcomptype())!=(1,2,16000,"NONE"):
                raise ValueError("unexpected PCM")
            pcm=f.readframes(f.getnframes())
        started=time.monotonic()
        self.send({"reset":True})
        self._until("reset")
        for i in range(0,len(pcm),32000):
            self.send({"pcm16_b64":base64.b64encode(pcm[i:i+32000]).decode("ascii")})
        self.send({"flush":True})
        text=self._until("flushed",timeout=90).strip().upper()
        return text,round((time.monotonic()-started)*1000)

    def close(self):
        if self.proc is not None:
            try:self.proc.stdin.close()
            except (OSError,ValueError):pass
            try:self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
            if self.thread is not None:self.thread.join(timeout=2)
            self.proc.stdout.close()
        if self.stderr is not None:self.stderr.close()

    def __exit__(self,*args):
        self.close()

class DeepCWRadioLab(RadioStreamLab):
    def __init__(self,mode,scenario,out,upstream):
        super().__init__(mode,scenario,out,speed=0)
        self.upstream=Path(upstream)
        self.worker=None

    def turn(self,step,tx=None):
        baseline=super().turn(step,tx)
        entry=self.trace[-1]
        actual,ms=self.worker.decode(self.out/entry["rx_wav"])
        # Physical no-signal detector is independent of the decoder. Do
        # not promote hallucinated characters on an all-silence burst.
        accepted=actual if entry["signal_seen"] else ""
        entry.update(goertzel_rx=baseline,deepcw_raw=actual,decoded_rx=accepted,
                     deepcw_processing_ms=ms,deepcw_worker_pid=self.worker.proc.pid)
        return accepted

    def run(self):
        with Worker(self.upstream,self.out/"deepcw.stderr.txt") as worker:
            self.worker=worker
            result=super().run()
        return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    rows=[]
    for (mode,scenario),expected in EXPECTED.items():
        try:
            lab=DeepCWRadioLab(mode,scenario,a.out/(mode+"-"+scenario),a.upstream)
            got=lab.run()
            preview=got["simulated_preview"]
            good_preview=(preview is None if expected!="COMPLETE" else
                bool(preview and preview["callsign"]=="T1TEST" and
                preview["sent_nr"]=="10M" and preview["rcvd_nr"]=="13P"))
            passed=(got["status"]==expected and good_preview and
                    not got["rf_enabled"] and not got["real_log_written"])
            row={"mode":mode,"scenario":scenario,"expected":expected,
                 "actual":got["status"],"passed":passed,"error":got["error"],
                 "rx":[{"step":t["step"],"decoded":t.get("decoded_rx"),
                        "deepcw_raw":t.get("deepcw_raw"),"goertzel":t.get("goertzel_rx"),
                        "processing_ms":t.get("deepcw_processing_ms"),
                        "planned_tx":t.get("planned_tx")} for t in got["trace"]]}
        except Exception as exc:
            row={"mode":mode,"scenario":scenario,"expected":expected,
                 "actual":"ERROR","passed":False,"error":str(exc)}
        rows.append(row)
        print(json.dumps(row,ensure_ascii=True),flush=True)
    result={"virtual_only":True,"real_log_written":False,"rf_enabled":False,
            "model_sha256":hashlib.sha256((a.upstream/"model.onnx").read_bytes()).hexdigest(),
            "passed":sum(x["passed"] for x in rows),"total":len(rows),"cases":rows}
    (a.out/"deepcw-qso-summary.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(json.dumps({"deepcw_qso_passed":result["passed"],"total":result["total"]}),flush=True)
    return 0 if result["passed"]==result["total"] else 1

if __name__=="__main__":
    raise SystemExit(main())
