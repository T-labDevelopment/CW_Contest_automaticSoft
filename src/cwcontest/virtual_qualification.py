"""Virtual-only IC-705/CW system qualification. Never opens hardware."""
from dataclasses import asdict
from datetime import datetime
import argparse
import json
import math
from pathlib import Path
import random
import struct
import time

from .audio_cw import decode_samples
from .candidate_selection import evaluate_candidates
from .contest_radio import classify_radio
from .core import JST, _exchange_valid
from .desktop_data import DesktopSettings
from .ic705_receive import read_ic705_snapshot, IC705_ADDRESS, READS
from .ic7300 import IC7300, CIVError, FrameParser, make_frame, make_cw_text_frame
from .qso_session import QSOStateError
from .s_and_p import SPSession
from .virtual_peer import ALPHABET, RATE, synthesize_pcm, decode_pcm_reference, save_pcm
from .virtual_stream import StreamLab

class VirtualWire:
    """SerialLike with dynamic registers, byte fragmentation and fake CW sink."""
    def __init__(self):
        self.address = IC705_ADDRESS
        self.identity = IC705_ADDRESS
        self.frequency = 7025000
        self.mode = 3
        self.meter = 120
        self.pitch = 170
        self.speed = 85
        self.power = 128
        self.break_in = 1
        self.tx = 0
        self.connected = True
        self.reject = set()
        self.pending = bytearray()
        self.writes = []
        self.messages = []
        self.closed = False

    def write(self, data):
        if not self.connected or self.closed:
            raise CIVError("virtual serial disconnected")
        self.writes.append(data.hex())
        parsed = FrameParser().feed(data)
        if len(parsed) != 1 or parsed[0].destination != self.address or parsed[0].source != 0xe0:
            return len(data)
        cmd = parsed[0].data
        def bcd(n): return bytes.fromhex(f"{n:04d}")
        freq = bytes.fromhex(f"{self.frequency:010d}")[::-1]
        values = {b"\x19\x00": bytes([self.identity]), b"\x03":freq,
                  b"\x04":bytes([self.mode,1]), READS["s_meter"]:bcd(self.meter),
                  READS["cw_pitch"]:bcd(self.pitch), READS["key_speed"]:bcd(self.speed),
                  READS["rf_setting"]:bcd(self.power), READS["break_in"]:bytes([self.break_in]),
                  READS["tx_status"]:bytes([self.tx])}
        if cmd in self.reject:
            response = b"\xfa"
        elif cmd in values:
            response = cmd + values[cmd]
        elif cmd[:1] == b"\x17" and 2 <= len(cmd) <= 31 and cmd != b"\x17\xff":
            text = cmd[1:].decode("ascii")
            if self.tx or self.mode != 3 or not self.break_in:
                response = b"\xfa"
            else:
                self.messages.append(text)
                self.tx = 1
                response = b"\xfb"
        elif cmd == b"\x17\xff":
            self.tx = 0
            response = b"\xfb"
        else:
            response = b"\xfa"
        self.pending.extend(data)  # echo
        self.pending.extend(make_frame(response,destination=0xe0,source=self.address))
        return len(data)

    def read(self,size=1):
        if not self.connected or self.closed:
            raise CIVError("virtual serial disconnected")
        n = min(size,3)
        data=bytes(self.pending[:n]); del self.pending[:n]
        return data

    def close(self):
        self.closed=True

def snapshot(rig):
    if rig.read_transceiver_id() != IC705_ADDRESS:
        raise CIVError("virtual wrong ID")
    return read_ic705_snapshot(rig)

def validate_snapshot(s, expected_frequency=7025000):
    if (s.frequency_hz != expected_frequency or s.mode != "CW" or s.tx_status != 0
        or s.break_in not in (1,2) or not classify_radio(s.frequency_hz,s.mode).eligible_for("ALL_JA")):
        raise CIVError("virtual transmit gate rejected state")

class RunFrequencyLock:
    """Virtual RUN policy: one dial frequency from start to explicit stop.

    Audio lane pitch is not a VFO setting. No CAT tuning commands are issued.
    A change or read failure latches STOP, even if the dial is restored.
    A new instance is required for a new explicit RUN start.
    """
    def __init__(self, rig):
        self.rig = rig
        self.frequency_hz = None
        self.stopped = False

    def start(self):
        if self.stopped or self.frequency_hz is not None:
            raise CIVError("RUN already started or stopped; explicit new start required")
        try:
            s = snapshot(self.rig)
            validate_snapshot(s, expected_frequency=s.frequency_hz)
            self.frequency_hz = s.frequency_hz
            return s
        except Exception:
            self.stopped = True
            raise

    def check(self):
        if self.stopped or self.frequency_hz is None:
            raise CIVError("RUN stopped or not started")
        try:
            s = snapshot(self.rig)
            validate_snapshot(s, expected_frequency=self.frequency_hz)
            return s
        except Exception:
            self.stopped = True
            raise

    def poll(self, expected_tx=0):
        """Fast read-only check, same serial owner as TX, no concurrent parser.

        Virtual TX has a defined state. Real transceiver timing is not modeled
        as a verified physical TX indication. A failed read always stops RUN.
        """
        if self.stopped or self.frequency_hz is None:
            raise CIVError("RUN stopped or not started")
        try:
            if (self.rig.read_frequency_hz()!=self.frequency_hz
                or self.rig.read_mode()!="CW"
                or self.rig.read_break_in() not in (1,2)
                or self.rig.read_tx_status()!=expected_tx):
                raise CIVError("RUN in-burst monitor rejected radio state")
        except Exception:
            self.stopped=True
            raise

    def stop(self):
        self.stopped = True

class RadioStreamLab(StreamLab):
    """Existing PCM lab with actual CI-V read/17h driver on a fake wire."""
    def __init__(self,*args,**kw):
        super().__init__(*args,**kw)
        self.wire=VirtualWire()
        self.rig=IC7300(self.wire, timeout_s=.05, radio_address=IC705_ADDRESS)
        self.run_lock=RunFrequencyLock(self.rig) if self.mode=="RUN" else None
        self.pcm_blocks_since_poll=0
        self.last_poll=0.0
        self.poll_count=0
        self.pcm_tx_active=False

    def _poll_run(self, force=False):
        if not self.run_lock:
            return
        if (force or self.pcm_blocks_since_poll>=5 or
                time.monotonic()-self.last_poll>=.1):
            self.run_lock.poll(expected_tx=int(self.pcm_tx_active))
            self.poll_count+=1
            self.pcm_blocks_since_poll=0
            self.last_poll=time.monotonic()

    def on_pcm_block(self,phase):
        self.pcm_blocks_since_poll+=1
        self._poll_run()

    def on_pcm_wait(self):
        self._poll_run(force=True)

    def on_tx_audio_finished(self):
        # Virtual keying ends before receiving the other station's audio.
        self.wire.tx=0
        self.pcm_tx_active=False
        self._poll_run(force=True)

    def turn(self,step,tx=None):
        if self.run_lock:
            s=self.run_lock.start() if self.run_lock.frequency_hz is None else self.run_lock.check()
        else:
            s=snapshot(self.rig)
            validate_snapshot(s)
        before_trace=len(self.trace)
        before_polls=self.poll_count
        try:
            if tx is not None:
                n=len(self.wire.messages)
                # This object has only an in-memory SerialLike, no hardware path.
                self.rig.transmit_once(tx,user_armed=True,radio_menu_confirmed=True)
                if len(self.wire.messages)!=n+1 or self.rig.read_tx_status()!=1:
                    raise CIVError("virtual CW command not accepted")
                tx=self.wire.messages[-1]
                self.pcm_tx_active=True
            self._poll_run(force=True)
            decoded=super().turn(step,tx)
            if self.run_lock:
                self.run_lock.check()
            self.trace[-1]["virtual_radio"]=asdict(s)
            if self.run_lock:
                self.trace[-1]["run_locked_frequency_hz"]=self.run_lock.frequency_hz
            self.trace[-1]["virtual_tx_finished"]=self.rig.read_tx_status()==0
            self.trace[-1]["virtual_civ_writes"]=list(self.wire.writes)
            return decoded
        except Exception as exc:
            if self.run_lock:
                self.run_lock.stop()
            # Only the virtual wire is touched here. Do not claim abort ACK
            # or real RF cessation when the connection is lost.
            abort_requested=False
            if self.pcm_tx_active or self.wire.tx:
                try:
                    self.rig.abort()
                    abort_requested=True
                except Exception:
                    pass
            if len(self.trace)>before_trace:
                self.trace[-1].update(run_stopped=bool(self.run_lock),
                    stop_reason=str(exc),virtual_abort_requested=abort_requested,
                    virtual_civ_writes=list(self.wire.writes))
            raise
        finally:
            self.wire.tx=0
            self.pcm_tx_active=False
            if len(self.trace)>before_trace:
                self.trace[-1]["run_inburst_polls"]=self.poll_count-before_polls

def render(text,wpm=20,tone=700,amp=.6,noise=0.0,qsb=0.0,seed=1):
    """Deterministic synthetic test signals, no RF. Gaussian noise RMS."""
    rng=random.Random(seed)
    dot=round(RATE*1.2/wpm)
    out=[]
    def add(on,n):
        start=len(out)
        for i in range(n*dot):
            t=(start+i)/RATE
            fading=1-qsb*(.5+.5*math.sin(2*math.pi*.7*t))
            v=amp*fading*math.sin(2*math.pi*tone*t) if on else 0
            out.append(max(-1,min(1,v+(rng.gauss(0,noise) if noise else 0))))
    add(False,5)
    for j,w in enumerate(text.split()):
        if j:add(False,7)
        for k,c in enumerate(w):
            if k:add(False,3)
            for m,s in enumerate(ALPHABET[c]):
                if m:add(False,1)
                add(True,1 if s=="." else 3)
    add(False,7)
    return out

def mix(a,b):
    return [max(-1,min(1,(a[i] if i<len(a) else 0)+(b[i] if i<len(b) else 0)))
            for i in range(max(len(a),len(b)))]

def distance(a,b):
    row=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        new=[i]
        for j,y in enumerate(b,1):
            new.append(min(new[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=new
    return row[-1]

def channel_report(out):
    out=Path(out); out.mkdir(parents=True,exist_ok=False)
    cases=[]
    text="CQ TEST T1TEST"
    conditions=[(f"wpm_{w}",w,700,.6,0,0,0) for w in (15,20,25,30,35,40)]
    conditions += [(f"offset_{hz}",20,hz,.6,0,0,0) for hz in (650,675,725,750)]
    conditions += [(f"noise_{n}",20,700,.4,n,0,0) for n in (.02,.08,.16,.30)]
    conditions += [("qsb",20,700,.6,0,.8,0),("qsb_noise",20,700,.5,.12,.8,0)]
    conditions += [(f"qrm_{d}",20,700,.45,0,0,d) for d in (25,50,100,200)]
    for index,(name,w,t,a,n,f,d) in enumerate(conditions):
        samples=render(text,w,t,a,n,f,index)
        if d:
            samples=mix(samples,render("CQ TEST T2TEST",20,700+d,.35))
        now=time.monotonic()
        got=decode_samples(samples,RATE,700)
        path=out/(name+".wav")
        save_pcm(path,b"".join(struct.pack("<h",round(max(-1,min(1,v))*32767)) for v in samples))
        cases.append(dict(case=name,expected=text,decoded=got.text,exact=got.text==text,
                          cer=distance(text,got.text)/len(text),wpm=w,tone_hz=t,
                          noise_rms=n,qsb_depth=f,qrm_offset_hz=d,
                          processing_ms=round((time.monotonic()-now)*1000),wav=path.name))
    result={"virtual_only":True,"decoder":"existing Goertzel","cases":cases,
            "exact_count":sum(x["exact"] for x in cases),"total":len(cases)}
    (out/"channel-report.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    return result

class Worked:
    def __init__(self):self.keys=set()
    def already_worked(self,settings,call,band):return (band,call) in self.keys

def tournament(out,rounds=4):
    """Sequential multiple stations and duplicates; no real logging.
    Uses the existing S&P FSM and candidate selection; each TX is checked
    through an independent audio decoder at the peer.
    """
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    now=datetime(2026,12,9,12,tzinfo=JST)
    settings=DesktopSettings(station_callsign="T0TEST",sent_nr="10M",
        contest_start_jst="2026-12-09 00:00",contest_end_jst="2026-12-10 00:00",
        operation_mode="S_AND_P").checked()
    worked=Worked(); events=[]
    radio=classify_radio(7025000,"CW")
    def rx(text):return decode_samples(render(text),RATE,700).text
    def tx(text,expected):
        frame=FrameParser().feed(make_cw_text_frame(text))[0]
        returned=decode_pcm_reference(synthesize_pcm(frame.data[1:].decode("ascii")))
        if returned!=expected:raise ValueError("peer rejected response")
    for r in range(rounds):
        for index in range(1,7):
            call=f"T{index}TEST"
            s=SPSession(settings.station_callsign,settings.sent_nr,"7")
            try:
                target=s.hear_cq(rx(f"CQ TEST {call} {call}"))
                if not evaluate_candidates(worked,settings,radio,[target],now_jst=now)[0].eligible:
                    status="DUPLICATE"
                else:
                    tx(s.call_station(),"T0TEST")
                    if not s.hear_pickup(rx("T0TEST")):raise ValueError("pickup failed")
                    if index==6:
                        s.hear_exchange(rx("5NN 13"))  # deliberately incomplete
                    else:
                        s.hear_exchange(rx("5NN 13P"))
                    if not _exchange_valid("ALL_JA",s.their_exchange):raise QSOStateError("bad NR")
                    tx(s.send_my_exchange(),"599 10M")
                    if not s.hear_completion(rx("TU")):raise ValueError("missing TU")
                    q=s.preview_qso(when_jst=now,operator_confirmed=True)
                    worked.keys.add(("7",q.callsign))
                    status="COMPLETE" if q.callsign==call and q.rcvd_nr=="13P" else "WRONG"
            except QSOStateError:
                status="HOLD"
            except Exception as exc:
                status="ERROR:"+str(exc)
            events.append({"round":r,"station":call,"status":status})
    result={"virtual_only":True,"rf_enabled":False,"real_log_written":False,"rounds":rounds,
            "events":events,"counts":{k:sum(x["status"]==k for x in events)
                  for k in ("COMPLETE","DUPLICATE","HOLD","WRONG")}}
    (out/"tournament.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--rounds",type=int,default=8,choices=range(1,101))
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False)
    results={}
    for mode in ("RUN","SP"):
        results[mode]=RadioStreamLab(mode,"normal",a.out/mode).run()
    results["channel"]=channel_report(a.out/"channel")
    results["tournament"]=tournament(a.out/"tournament",a.rounds)
    counts=results["tournament"]["counts"]
    ok=(all(results[m]["status"]=="COMPLETE" for m in ("RUN","SP"))
        and counts=={"COMPLETE":5,"DUPLICATE":5*(a.rounds-1),"HOLD":a.rounds,"WRONG":0}
        and results["channel"]["cases"][1]["exact"])
    summary={"passed":ok,"virtual_only":True,"channel_exact":results["channel"]["exact_count"],
             "channel_total":results["channel"]["total"],"tournament_counts":counts,
             "radio_status":{m:results[m]["status"] for m in ("RUN","SP")}}
    (a.out/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary))
    return 0 if ok else 1

if __name__=="__main__":
    raise SystemExit(main())
