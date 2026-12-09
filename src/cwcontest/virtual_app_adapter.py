"""Packaged-app virtual PCM adapter; no physical devices or real logs.

The GUI has its own process. The peer in that process is an independent
reference decoder with a local PCM queue, not the subprocess-pipe lab.
The established subprocess tests remain unchanged.
"""
from pathlib import Path
from types import SimpleNamespace
from threading import Event
import os
import time

from .virtual_loop import VirtualLab, EXPECTED
from .virtual_qualification import RadioStreamLab
from .virtual_stream import receive, blocks_for, BLOCK_BYTES
from .virtual_peer import decode_pcm_reference, expected_exchange

class Cancelled(RuntimeError):
    pass

class LocalPeer:
    """The peer receives PCM only; it does not receive planned TX text."""
    def __init__(self,mode,scenario):
        self.mode=mode
        self.scenario=scenario
        self.step=0
        self.incoming=[]
        self.received=[]
    def write(self,block):
        if len(block)!=BLOCK_BYTES:
            raise ValueError("invalid virtual PCM block")
        self.incoming.append(bytes(block))
        return len(block)
    def flush(self):
        pass
    def respond(self):
        blocks=iter(self.incoming)
        burst=receive(lambda:next(blocks,b""))
        if next(blocks,None) is not None:
            raise ValueError("extra virtual PCM after burst")
        actual=decode_pcm_reference(burst.pcm) if burst.signal_seen else ""
        expected,answer=expected_exchange(self.mode,self.scenario,self.step)
        if actual!=expected:
            raise ValueError("virtual peer rejected returned audio")
        self.received.append(actual)
        self.step+=1
        self.incoming.clear()
        return blocks_for(answer)

class GuiRadioLab(RadioStreamLab):
    """Adapter for the same CI-V/FSM/PCM path in a frozen Windows app."""
    def __init__(self,mode,scenario,out,*,cancel=None,notify=None,realtime=False):
        super().__init__(mode,scenario,out,speed=int(realtime))
        self.cancel=cancel or Event()
        self.notify=notify or (lambda event:None)
        self.peer=LocalPeer(mode,scenario)
        self.proc=SimpleNamespace(stdin=self.peer,pid=os.getpid())
        self.realtime=realtime
        self.rx_deadline=0.0
    def _check_cancel(self):
        if self.cancel.is_set():
            if self.run_lock:self.run_lock.stop()
            raise Cancelled("virtual operator STOP")
    def on_pcm_block(self,phase):
        self._check_cancel()
        super().on_pcm_block(phase)
    def on_pcm_wait(self):
        self._check_cancel()
        super().on_pcm_wait()
    def on_tx_audio_finished(self):
        self._check_cancel()
        super().on_tx_audio_finished()
        for block in self.peer.respond():
            self.queue.put(block)
        self.rx_deadline=time.monotonic()
    def _read(self):
        if self.realtime:
            self.rx_deadline+=.02
            self.cancel.wait(max(0,self.rx_deadline-time.monotonic()))
        self._check_cancel()
        return super()._read()
    def turn(self,step,tx=None):
        self._check_cancel()
        self.notify({"kind":"turn","step":step,"tx":tx})
        before=len(self.trace)
        try:
            result=super().turn(step,tx)
            self._check_cancel()
            self.notify({"kind":"rx","step":step,"rx":result,
                         "frequency_hz":self.wire.frequency,
                         "peer_decoded_tx":self.peer.received[-1]})
            return result
        finally:
            if len(self.trace)>before:
                self.trace[-1]["transport"]="local-pcm-queue"
                self.trace[-1].pop("peer_pid",None)
                self.trace[-1]["peer_process_separate"]=False
                if len(self.peer.received)>step:
                    self.trace[-1]["peer_decoded_tx"]=self.peer.received[step]
    def run(self):
        # Never launch sys.executable -m from a frozen executable.
        result=VirtualLab.run(self)
        if self.cancel.is_set() and result["status"]!="COMPLETE":
            result["status"]="STOPPED"
            result["simulated_preview"]=None
        result["transport"]="local-pcm-queue"
        result["peer_process_separate"]=False
        result["frequency_hz"]=self.wire.frequency
        result["expected_status"]=EXPECTED[(self.mode,self.scenario)]
        result["passed"]=result["status"]==result["expected_status"]
        if self.run_lock:self.run_lock.stop()
        import json
        (self.out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        return result
