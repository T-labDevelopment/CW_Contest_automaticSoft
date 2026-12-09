"""Repeated virtual RUN CQ cycles with randomized clean audio faults.
No hardware, no real ledger, no real-time sleep. Measures actual elapsed time.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import random
import time

from .core import JST
from .qso_session import Session
from .virtual_contest_recovery import scan,select,Recovery,verify_tx,LOCAL
from .virtual_qualification import render,mix,VirtualWire,RunFrequencyLock
from .ic7300 import IC7300, FrameParser
from .ic705_receive import IC705_ADDRESS, READS

def run(cycles,seed):
    rng=random.Random(seed); worked=set(); rows=[]
    started=time.monotonic()
    wire=VirtualWire()
    rig=IC7300(wire,timeout_s=.05,radio_address=IC705_ADDRESS)
    lock=RunFrequencyLock(rig)
    lock.start()
    def send(text, expected):
        lock.check()
        before=len(wire.messages)
        rig.transmit_once(text,user_armed=True,radio_menu_confirmed=True)
        if len(wire.messages)!=before+1 or rig.read_tx_status()!=1:
            raise RuntimeError("virtual CW command not accepted")
        try:
            result=verify_tx(wire.messages[-1],expected)
        finally:
            wire.tx=0  # modeled virtual keying completion only
        lock.check()
        return result
    for i in range(cycles):
        # Different synthetic calls; reused every ten slots to exercise
        # duplicate rejection. Truth is used only by the peer and evaluator.
        call=f"T{1+i%9}TEST"
        other=f"T{1+(i+1)%9}TEST"
        s=Session(LOCAL,"10M","7")
        trace=[send(s.begin_cq(),"CQ TEST T0TEST T0TEST")]
        pitch=650
        # Clean one-lane CQ response; the other caller in mixed trials has
        # weaker signal and 300Hz offset. No real-world signal assumptions.
        mixed=(i%4==0)
        def capture():
            a=render(call+" "+call,tone=pitch,amp=.6)
            return mix(a,render(other+" "+other,tone=950,amp=.30)) if mixed else a
        lanes1=scan(capture(),i)
        lanes2=scan(capture(),i)
        chosen=select(lanes1,lanes2,worked=worked)
        if not chosen:
            rows.append({"cycle":i,"status":"NO_CANDIDATE","tx":trace,"calls":[call,other] if mixed else [call]})
            continue
        target,lane=chosen
        true={call:pitch}
        if mixed:true[other]=950
        if target not in true or target in worked:
            rows.append({"cycle":i,"status":"WRONG","target":target});continue
        s.receive_call(target,raw=lane.text,confidence=0.0)
        trace.append(send(s.approve_call(),target+" 599 10M"))
        recovery=Recovery(s,lane)
        scenario=rng.choice(("normal","retry","wrong_lane","conflict","silence"))
        p=true[target]
        correct=target+" 5NN 1NP"
        fixtures={
            "normal":[(correct,p)],
            "retry":[("5NN 1N",p),(correct,p)],
            "wrong_lane":[("5NN 13P",950 if p==650 else 650),(correct,p)],
            "conflict":[("5NN 13P",p),("5NN 1NP",p),("5NN 13P",p)],
            "silence":[("",p),("",p),("",p)]
        }[scenario]
        status="HOLD"; preview=None
        for text,hz in fixtures:
            action,tx=recovery.observe(scan(render(text,tone=hz),i))
            if tx:trace.append(send(tx,tx))
            if action=="ACCEPT":
                s.confirm_ack_finished()
                q=s.commit(when_jst=datetime.now(JST),operator_confirmed=True)
                preview={"call":q.callsign,"nr":q.rcvd_nr}
                status="COMPLETE" if q.callsign==target and q.rcvd_nr=="19P" and scenario not in ("conflict","silence") else "WRONG"
                if status=="COMPLETE":worked.add(target)
                break
            if action=="ABORT":break
        expected="HOLD" if scenario in ("conflict","silence") else "COMPLETE"
        if status!=expected:status="WRONG"
        rows.append({"cycle":i,"scenario":scenario,"target":target,"status":status,"tx":trace,"preview":preview})
    lock.check()
    lock.stop()
    commands=[FrameParser().feed(bytes.fromhex(x))[0].data for x in wire.writes]
    allowed={b"\x19\x00",b"\x03",b"\x04",*READS.values()}
    unexpected=[x.hex() for x in commands if x not in allowed and x[:1]!=b"\x17"]
    if unexpected:raise RuntimeError("unexpected CAT write: "+str(unexpected))
    return {"virtual_only":True,"rf_enabled":False,"real_log_written":False,
            "run_frequency_hz":lock.frequency_hz,"final_frequency_hz":wire.frequency,
            "unexpected_cat_commands":unexpected,"virtual_cw_commands":len(wire.messages),
            "cycles":cycles,"seed":seed,"elapsed_s":round(time.monotonic()-started,3),
            "unique_worked":len(worked),"counts":{k:sum(x["status"]==k for x in rows)
              for k in ("COMPLETE","NO_CANDIDATE","HOLD","WRONG")},"events":rows}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cycles",type=int,default=60,choices=range(1,301))
    p.add_argument("--seed",type=int,default=705)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    result=run(a.cycles,a.seed)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2)
    print(json.dumps({k:v for k,v in result.items() if k!="events"}))
    return int(result["counts"]["WRONG"]>0 or result["counts"]["COMPLETE"]==0)

if __name__=="__main__":raise SystemExit(main())
