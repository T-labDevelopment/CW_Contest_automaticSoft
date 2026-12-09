"""Actual upstream ONNX comparison; no RF and no QSO decisions."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import wave
from .virtual_qualification import distance

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--upstream",required=True,type=Path)
    p.add_argument("--channel",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    model=a.upstream/"model.onnx";meta=a.upstream/"model.onnx.json"
    decoder=a.upstream/"examples/python/decode_morse.py"
    worker=Path(__file__).resolve().parents[2]/"scripts/deepcw_stream_worker.py"
    cases=json.loads((a.channel/"channel-report.json").read_text())["cases"]
    results=[]
    for case in cases:
        with wave.open(str(a.channel/case["wav"]),"rb") as f:
            pcm=f.readframes(f.getnframes())
        packets=[{"pcm16_b64":base64.b64encode(pcm[i:i+32000]).decode("ascii")}
                 for i in range(0,len(pcm),32000)]
        packets.append({"flush":True})
        start=time.monotonic()
        r=subprocess.run([sys.executable,"-u",str(worker),"--decoder",str(decoder),
            "--model",str(model),"--metadata",str(meta)],
            input="\n".join(map(json.dumps,packets))+"\n",text=True,encoding="utf-8",
            capture_output=True,timeout=90)
        events=[json.loads(line) for line in r.stdout.splitlines() if line.strip()]
        if r.returncode or any(x.get("kind") in ("fatal","error") for x in events) or not any(x.get("kind")=="flushed" for x in events):
            raise RuntimeError(f"DeepCW worker failed: {events[-3:]} {r.stderr[-1000:]}")
        text="".join(x["text"] for x in events if x["kind"]=="text").strip().upper()
        results.append(dict(case=case["case"],expected=case["expected"],deepcw=text,
            goertzel=case["decoded"],deepcw_exact=text==case["expected"],
            goertzel_exact=case["exact"],deepcw_cer=distance(case["expected"],text)/len(case["expected"]),
            processing_ms=round((time.monotonic()-start)*1000)))
    import numpy, onnxruntime
    result={"virtual_only":True,"model_sha256":hashlib.sha256(model.read_bytes()).hexdigest(),
        "metadata_sha256":hashlib.sha256(meta.read_bytes()).hexdigest(),
        "numpy":numpy.__version__,"onnxruntime":onnxruntime.__version__,
        "deepcw_exact":sum(x["deepcw_exact"] for x in results),
        "goertzel_exact":sum(x["goertzel_exact"] for x in results),"total":len(results),"cases":results}
    a.out.write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="cases"}))

if __name__=="__main__":main()
