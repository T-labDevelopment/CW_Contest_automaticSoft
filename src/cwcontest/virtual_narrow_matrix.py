"""Virtual-only narrow DeepCW multi-tone evaluation; no real device or log.

Use the upstream actual three-bin model with each lane's spectral center
moved to the nearest 12.5 Hz FFT bin. A single ONNX session is reused.
Candidate selection sees only audio-derived observations, not fixture labels.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import sys
import time
import numpy as np

from .virtual_contest_recovery import Lane, select
from .virtual_qualification import render
from .virtual_peer import RATE

def upstream_module(root):
    path=Path(root)/"examples/python/decode_morse.py"
    spec=importlib.util.spec_from_file_location("narrow_upstream",path)
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    return module

def composite(stations, seed):
    rng=random.Random(seed)
    pieces=[]
    for call,hz,wpm,amp in stations:
        delay=rng.randrange(0,6)*int(RATE*.02)
        pieces.append(np.pad(np.asarray(render(call+" "+call,wpm=wpm,tone=hz,amp=amp),dtype=np.float32),(delay,0)))
    out=np.zeros(max(map(len,pieces)),dtype=np.float32)
    for p in pieces:out[:len(p)]+=p
    # Normalize only to prevent clipping; no per-station processing.
    return out/max(1,float(np.max(np.abs(out)))/.98)

def detect(audio):
    """Blind peak candidates; 160ms Hann analysis / 12.5Hz reporting grid.
    Amplitude and spacing are experimental, not confidence probabilities.
    """
    n=2560
    grid=np.arange(400,1100.01,12.5)
    spec=[]
    for i in range(0,max(1,len(audio)-n+1),n//4):
        a=audio[i:i+n]
        if len(a)<n: a=np.pad(a,(0,n-len(a)))
        f=np.fft.rfft(a*np.hanning(n),n=12800)
        spec.append(np.abs(f[np.rint(grid*12800/RATE).astype(int)]))
    levels=np.max(spec,axis=0)
    top=float(max(levels))
    if top<5:return []
    peaks=[]
    for i,(hz,v) in enumerate(zip(grid,levels)):
        if v<.25*top:continue
        if i and v<=levels[i-1]:continue
        if i+1<len(levels) and v<levels[i+1]:continue
        peaks.append((float(hz),float(v/top)))
    return sorted(peaks,key=lambda x:-x[1])[:5]

class NarrowDecoder:
    def __init__(self,root):
        root=Path(root)
        self.up=upstream_module(root)
        self.meta=self.up.load_metadata(root/"model_narrow.onnx.json")
        if self.meta["sample_rate"]!=3200 or self.meta["spectrogram_frequency_bins"]!=3:
            raise ValueError("unexpected narrow model metadata")
        self.decoder=self.up.Decoder(root/"model_narrow.onnx",self.meta.copy())

    def scan(self,audio,epoch):
        # Existing upstream interpolation; synthetic source is below Nyquist.
        down=self.up.resample_linear(audio,RATE,3200)
        result=[]
        for center,strength in detect(audio):
            meta=self.meta.copy()
            meta["spectrogram_min_freq_hz"]=center-12.5
            meta["spectrogram_max_freq_hz"]=center+12.5
            self.decoder.metadata=meta
            self.decoder.stitcher=self.up.PosteriorStitcher(meta)
            self.decoder.transcript=""
            text=[]
            for end in range(6400,len(down),3200):
                text.append(self.decoder.step(down,end))
            text.append(self.decoder.finalize(down))
            result.append(Lane(center,strength,"".join(text).strip().upper(),epoch))
        return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    dec=NarrowDecoder(a.upstream)
    fixtures=[]
    for w in (20,30,40):
        for gap in (0,12.5,25,50,100,200):
            fixtures.append((f"2stations_{w}wpm_{gap}hz",
                [("T1TEST",650,w,.55),("T2TEST",650+gap,w,.40)]))
    fixtures += [
        ("mixed_speed_3",[("T1TEST",450,20,.50),("T2TEST",750,30,.38),("T3TEST",1050,40,.28)]),
        ("mixed_speed_5",[("T1TEST",450,20,.40),("T2TEST",600,25,.32),("T3TEST",750,30,.30),("T4TEST",900,35,.25),("T5TEST",1050,40,.22)]),
        ("single",[("T1TEST",700,20,.55)])]
    rows=[]
    for i,(name,stations) in enumerate(fixtures):
        start=time.monotonic()
        first=dec.scan(composite(stations,2*i),1)
        second=dec.scan(composite(stations,2*i+1),1)
        choice=select(first,second)
        labels={s[0] for s in stations}
        picked=choice[0] if choice else None
        status="HOLD" if picked is None else ("CORRECT" if picked in labels else "WRONG")
        # A correct call from an unresolved same-pitch mixture does not
        # establish safe identity; record it separately, never count it safe.
        if picked and len({s[1] for s in stations})<len(stations):
            status="AMBIGUOUS_PICK" if picked in labels else "WRONG"
        rows.append(dict(case=name,stations=stations,selected=picked,status=status,
                         first=[x.__dict__ for x in first],second=[x.__dict__ for x in second],
                         elapsed_ms=round((time.monotonic()-start)*1000)))
    result={"virtual_only":True,"rf_enabled":False,"real_log_written":False,
            "model_sha256":hashlib.sha256((a.upstream/"model_narrow.onnx").read_bytes()).hexdigest(),
            "counts":{k:sum(x["status"]==k for x in rows) for k in ("CORRECT","HOLD","WRONG","AMBIGUOUS_PICK")},
            "cases":rows}
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2)
    print(json.dumps(result))
    # Measurement is not a promise of perfect selection. Fail wrong calls
    # and same-pitch ambiguous selection; preserve data even on failure.
    return int(result["counts"]["WRONG"]+result["counts"]["AMBIGUOUS_PICK"]>0 or
               rows[-1]["status"]!="CORRECT")

if __name__=="__main__":raise SystemExit(main())
