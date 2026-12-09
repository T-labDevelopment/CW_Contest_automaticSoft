"""Experimental virtual-only contest recovery and selective caller scan.

No device access, no real QSO log. Pitch is a candidate track, not proof
of RF identity. Fixed clean 20 WPM fixtures are not a production classifier.
"""
from dataclasses import dataclass
from datetime import datetime
import argparse
import json
import math
from pathlib import Path
import re

from .audio_cw import decode_samples, tone_amplitudes
from .core import JST, _exchange_valid
from .ic7300 import FrameParser, make_cw_text_frame
from .qso_session import Session, QSOStateError
from .s_and_p import SPSession
from .receive_monitor import extract_callsigns
from .virtual_peer import RATE, synthesize_pcm, decode_pcm_reference
from .virtual_qualification import render, mix

CUT = str.maketrans({"T":"0","N":"9","A":"1"})
NR = re.compile(r"(599|5NN|59N|5N9)\s*([0-9TNA]{2,6})\s*([HMLP])")
LOCAL = "T0TEST"

def normalize_exchange(text, contest="ALL_JA"):
    """Only the received numeric exchange field is expanded; never a call."""
    value = NR.fullmatch(" ".join(text.upper().split()))
    if not value:
        raise QSOStateError("incomplete or ambiguous exchange")
    nr = value.group(2).translate(CUT) + value.group(3)
    if not _exchange_valid(contest,nr):
        raise QSOStateError("invalid contest exchange")
    return "599 "+nr

@dataclass(frozen=True)
class Lane:
    pitch: int
    strength: float
    text: str
    epoch: int

def scan(samples, epoch=0):
    """Blind coarse peak scan from audio only, then existing tone decoder.
    4kHz averaged analysis, 100ms windows, 25Hz grid. Coarse pilot only.
    """
    down=[sum(samples[i:i+4])/4 for i in range(0,len(samples)-3,4)]
    grid=list(range(400,1101,25))
    levels=[max(tone_amplitudes(down,4000,f,window_ms=100),default=0.0) for f in grid]
    top=max(levels,default=0.0)
    peaks=[]
    for i,(f,v) in enumerate(zip(grid,levels)):
        if v<max(.10,.30*top):continue
        if i and v<=levels[i-1]:continue
        if i+1<len(levels) and v<levels[i+1]:continue
        peaks.append((f,v))
    # Do not claim separation for close peaks; keep explicit ambiguity.
    return [Lane(f,round(v,4),decode_samples(samples,RATE,f).text,epoch)
            for f,v in sorted(peaks,key=lambda item:-item[1])[:5]]

def exact_call(text):
    tokens=text.upper().split()
    calls=extract_callsigns(text)
    if len(calls)!=1 or not tokens or any(t!=calls[0] for t in tokens):
        return None
    return calls[0]

def select(first, second, *, worked=(), local=LOCAL):
    """RUN: select the strongest *eligible* confirmed caller by AF level.

    Require two matching captures; rank by the lower of their measured
    levels so a transient spike cannot alone win. Audio pitch and VFO
    proximity are never ranking criteria. No dictionary fill; no selection
    if the same call appears in multiple lanes. No radio tuning here.
    """
    if not first or not second:return None
    if len({x.epoch for x in first+second})!=1:return None
    possible=[]
    for a in first:
        call=exact_call(a.text)
        if not call or call==local or call in worked:continue
        if sum(exact_call(x.text)==call for x in first)!=1:continue
        matches=[b for b in second if exact_call(b.text)==call and abs(a.pitch-b.pitch)<=25]
        if len(matches)!=1 or sum(exact_call(x.text)==call for x in second)!=1:continue
        b=matches[0]
        if any(0<abs(b.pitch-x.pitch)<100 for x in second):continue
        # Strength is a per-lane audio measurement, not a whole-radio S meter.
        # Reject missing, nonfinite or negative levels rather than ranking them.
        if not all(math.isfinite(x.strength) and x.strength>0 for x in (a,b)):continue
        possible.append((min(a.strength,b.strength),call,b))
    if not possible:return None
    _,call,lane=max(possible,key=lambda x:(x[0],x[1]))
    return call,lane

class Recovery:
    """Wrapper of existing RUN/S&P FSM. Retry at most twice by default.
    Conservative rule: unaddressed exchanges need two matching full copies;
    no merging fragments. Explicitly addressed copies must name selected call
    in RUN (our call in S&P). All copies need the selected lane/epoch.
    """
    def __init__(self,session,lane,contest="ALL_JA",max_retries=2):
        if not 0<=max_retries<=5:raise ValueError("bad retry limit")
        self.session=session
        self.lane=lane
        self.contest=contest
        self.max_retries=max_retries
        self.retries=0
        self.previous=None
        self.aborted=False

    def invalidate(self):
        self.previous=None
        self.aborted=True
        self.session.abort()
        return "ABORT",None

    def retry(self,cmd):
        if self.retries>=self.max_retries:return self.invalidate()
        self.retries+=1
        return "RETRY",cmd

    def observe(self,lanes):
        if self.aborted:return "ABORT",None
        if any(x.epoch!=self.lane.epoch for x in lanes):
            return self.invalidate()
        if len(lanes)!=1 or abs(lanes[0].pitch-self.lane.pitch)>25:
            self.previous=None
            return self.retry("AGN?")
        text=lanes[0].text.upper().strip()
        calls=extract_callsigns(text)
        addressed=False
        if calls:
            expected=self.session.my_call if isinstance(self.session,SPSession) else self.session.their_call
            if calls!=[expected] or not text.startswith(expected+" "):
                self.previous=None
                return self.retry("AGN?")
            text=text[len(expected):].strip()
            addressed=True
        try:nr=normalize_exchange(text,self.contest)
        except QSOStateError:
            self.previous=None
            return self.retry("NR?")
        if not addressed and self.previous!=nr:
            self.previous=nr
            return self.retry("NR?")
        if isinstance(self.session,SPSession):
            self.session.hear_exchange(nr)
            tx=self.session.send_my_exchange()
        else:
            self.session.receive_exchange(nr,confidence=0.0)
            tx=self.session.approve_exchange()
        self.previous=None
        return "ACCEPT",tx

def verify_tx(message,expected):
    """Return audio independently decoded by the virtual peer."""
    f=FrameParser().feed(make_cw_text_frame(message))[0]
    actual=decode_pcm_reference(synthesize_pcm(f.data[1:].decode("ascii")))
    if actual!=expected:raise AssertionError((actual,expected))
    return actual

def run_scenario(name):
    """Clean synthetic two-caller RUN, separate single-lane replies.
    Includes deliberate wrong tone, wrong addressed call, and retries.
    """
    first=scan(mix(render("T1TEST T1TEST",tone=650,amp=.55),
                   render("T2TEST T2TEST",tone=950,amp=.35)),epoch=1)
    second=scan(mix(render("T1TEST T1TEST",tone=650,amp=.55),
                    render("T2TEST T2TEST",tone=950,amp=.35)),epoch=1)
    chosen=select(first,second,worked=("T1TEST",) if name=="worked" else ())
    if not chosen:raise AssertionError(("no selected caller",first,second))
    call,lane=chosen
    expected="T2TEST" if name=="worked" else "T1TEST"
    if call!=expected:raise AssertionError(("wrong selection",call,expected))
    s=Session(LOCAL,"10M","7")
    trace=[verify_tx(s.begin_cq(),"CQ TEST T0TEST T0TEST")]
    s.receive_call(call,raw=lane.text,confidence=0.0)
    trace.append(verify_tx(s.approve_call(),call+" 599 10M"))
    recovery=Recovery(s,lane)
    fixtures={
        "normal":[(call+" 5NN 1NP",lane.pitch,1)],
        "worked":[(call+" 5NN 1NP",lane.pitch,1)],
        "retry":[("5NN 1N",lane.pitch,1),("5NN 1NP",lane.pitch,1),("5NN 1NP",lane.pitch,1)],
        "wrong_lane":[("5NN 13P",950,1),(call+" 5NN 1NP",lane.pitch,1)],
        "wrong_call":[("T2TEST 5NN 13P",lane.pitch,1),(call+" 5NN 1NP",lane.pitch,1)],
        "conflict":[("5NN 13P",lane.pitch,1),("5NN 1NP",lane.pitch,1),("5NN 13P",lane.pitch,1)],
        "epoch":[("5NN 1NP",lane.pitch,2)],
        "silence":[("",lane.pitch,1),("",lane.pitch,1),("",lane.pitch,1)],
    }[name]
    expected_commands={
        "normal":["TU"],"worked":["TU"],"retry":["NR?","NR?","TU"],
        "wrong_lane":["AGN?","TU"],"wrong_call":["AGN?","TU"],
        "conflict":["NR?","NR?",None],"epoch":[None],"silence":["AGN?","AGN?",None]
    }[name]
    result="HOLD";preview=None
    for (text,pitch,epoch),want in zip(fixtures,expected_commands):
        lanes=scan(render(text,tone=pitch),epoch=epoch)
        status,command=recovery.observe(lanes)
        if command!=want:raise AssertionError((name,status,command,want,lanes))
        if command:trace.append(verify_tx(command,want))
        if status=="ACCEPT":
            s.confirm_ack_finished()
            q=s.commit(when_jst=datetime.now(JST),operator_confirmed=True)
            if q.callsign!=expected or q.rcvd_nr!="19P":raise AssertionError("wrong preview")
            preview={"call":q.callsign,"nr":q.rcvd_nr}
            result="COMPLETE"
            break
        if status=="ABORT":
            result="ABORT";break
    return {"scenario":name,"selected":call,"pitch":lane.pitch,"status":result,
            "tx":trace,"preview":preview,"retries":recovery.retries,
            "candidates":[x.__dict__ for x in second]}

def run_sp():
    s=SPSession(LOCAL,"10M","7")
    lanes=scan(render("CQ TEST T1TEST T1TEST",tone=700),epoch=1)
    lane=lanes[0]
    s.hear_cq(lane.text)
    trace=[verify_tx(s.call_station(),LOCAL)]
    if not s.hear_pickup(scan(render(LOCAL),epoch=1)[0].text):raise AssertionError("pickup")
    rec=Recovery(s,lane)
    for text,want in [("5NN 1N","NR?"),("5NN 1NP","NR?"),("5NN 1NP","599 10M")]:
        status,tx=rec.observe(scan(render(text),epoch=1))
        trace.append(verify_tx(tx,want))
    if status!="ACCEPT" or not s.hear_completion(scan(render("TU"),epoch=1)[0].text):
        raise AssertionError("SP incomplete")
    q=s.preview_qso(when_jst=datetime.now(JST),operator_confirmed=True)
    if q.rcvd_nr!="19P":raise AssertionError("SP wrong number")
    return {"scenario":"SP_retry","status":"COMPLETE","tx":trace,"preview":{"call":q.callsign,"nr":q.rcvd_nr}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",required=True,type=Path)
    a=p.parse_args()
    rows=[];passed=0
    for name in ("normal","worked","retry","wrong_lane","wrong_call","conflict","epoch","silence","SP_retry"):
        try:
            row=run_sp() if name=="SP_retry" else run_scenario(name)
            want="ABORT" if name in ("conflict","epoch","silence") else "COMPLETE"
            row["passed"]=row["status"]==want
        except Exception as e:
            row={"scenario":name,"status":"ERROR","passed":False,"error":str(e)}
        rows.append(row);passed+=row["passed"]
    result={"virtual_only":True,"rf_enabled":False,"real_log_written":False,
            "passed":passed,"total":len(rows),"scenarios":rows}
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2)
    print(json.dumps(result))
    return 0 if passed==len(rows) else 1

if __name__=="__main__":raise SystemExit(main())
