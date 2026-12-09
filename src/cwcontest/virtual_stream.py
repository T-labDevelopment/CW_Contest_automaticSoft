"""Persistent virtual half-duplex PCM link. No real radio or audio device.
20 ms blocks, no text or WAV messages on the wire. Fixed clean 20 WPM only.
"""
import argparse
from dataclasses import dataclass
from pathlib import Path
from queue import Queue, Empty
import struct
import subprocess
import sys
import threading
import time

from .audio_cw import decode_samples
from .ic7300 import make_cw_text_frame, FrameParser
from .virtual_loop import VirtualLab, EXPECTED, SCENARIOS
from .virtual_peer import (RATE, TONE, synthesize_pcm, save_pcm,
                           decode_pcm_reference, expected_exchange)

BLOCK_MS = 20
BLOCK_BYTES = RATE * BLOCK_MS // 1000 * 2
END_BLOCKS = 30  # 600 ms, exceeds the 420 ms inter-word gap at 20 WPM
NO_SIGNAL_BLOCKS = 50  # 1 second
MAX_BLOCKS = 4500  # 90 seconds
SILENCE = bytes(BLOCK_BYTES)

@dataclass
class Burst:
    pcm: bytes
    first_signal_s: float | None
    last_signal_s: float | None
    finished_s: float
    signal_seen: bool
    blocks: int

def receive(read_block, *, clock=time.monotonic):
    start = clock()
    first = last = None
    quiet = 0
    data = bytearray()
    for count in range(1, MAX_BLOCKS + 1):
        block = read_block()
        if len(block) != BLOCK_BYTES:
            raise EOFError("PCM link closed or truncated")
        data.extend(block)
        signal = any(abs(v[0]) > 5000 for v in struct.iter_unpack("<h", block))
        if signal:
            if first is None:
                first = clock() - start
            last = clock() - start
            quiet = 0
        else:
            quiet += 1
        if (first is None and quiet >= NO_SIGNAL_BLOCKS) or (first is not None and quiet >= END_BLOCKS):
            return Burst(bytes(data), first, last, clock()-start, first is not None, count)
    raise TimeoutError("PCM burst exceeded 90 seconds of samples")

def blocks_for(text):
    pcm = synthesize_pcm(text)
    # Exactly enough trailing zero blocks for the receiver to stop. The
    # original synthesis has 420 ms trailing silence; remove it then pad.
    if not text:
        return [SILENCE] * NO_SIGNAL_BLOCKS
    pcm = pcm[:-(RATE * 42 // 100 * 2)]
    pcm += bytes((-len(pcm)) % BLOCK_BYTES)
    return [pcm[i:i+BLOCK_BYTES] for i in range(0,len(pcm),BLOCK_BYTES)] + [SILENCE]*END_BLOCKS

def send(write, flush, blocks, speed, before_block=None):
    deadline = time.monotonic()
    for block in blocks:
        if speed:
            deadline += BLOCK_MS / 1000 / speed
            delay = deadline - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        if before_block is not None:
            before_block()
        write(block)
        flush()

def read_exact(reader):
    buf = bytearray()
    while len(buf) < BLOCK_BYTES:
        part = reader.read(BLOCK_BYTES - len(buf))
        if not part:
            break
        buf.extend(part)
    return bytes(buf)

def peer_main(mode, scenario, speed):
    # A single persistent child handles every turn. Schedule is local to peer;
    # received content arrives exclusively as binary PCM on stdin.
    for step in range(3 if mode == "RUN" else 4):
        burst = receive(lambda: read_exact(sys.stdin.buffer))
        expected, answer = expected_exchange(mode, scenario, step)
        actual = decode_pcm_reference(burst.pcm) if burst.signal_seen else ""
        if actual != expected:
            raise ValueError("peer rejected PCM response")
        send(sys.stdout.buffer.write, sys.stdout.buffer.flush, blocks_for(answer), speed)

class StreamLab(VirtualLab):
    def __init__(self, mode, scenario, out, speed=0):
        if speed not in (0, 1):
            raise ValueError("speed must be 0 (fast) or 1 (real time)")
        super().__init__(mode, scenario, out)
        self.speed = speed
        self.queue = Queue()
        self.proc = None

    def _reader(self):
        try:
            while True:
                block = read_exact(self.proc.stdout)
                self.queue.put(block)
                if len(block) != BLOCK_BYTES:
                    break
        except Exception:
            self.queue.put(b"")

    def on_pcm_block(self, phase):
        """Optional owner-thread hook, called before TX / after RX block."""

    def on_pcm_wait(self):
        """Optional owner-thread hook during waiting for a peer block."""

    def on_tx_audio_finished(self):
        """Optional hook before waiting for the peer's RX audio."""

    def _read(self):
        deadline=time.monotonic()+5
        while True:
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise TimeoutError("peer PCM read timeout")
            try:
                block=self.queue.get(timeout=min(.1,remaining))
            except Empty:
                self.on_pcm_wait()
                continue
            self.on_pcm_block("RX")
            return block

    def turn(self, step, tx=None):
        entry = {"step": step, "planned_tx": tx, "virtual_only": True,
                 "transport": "persistent-pcm-pipe", "peer_pid": self.proc.pid,
                 "clock_speed": self.speed}
        self.trace.append(entry)
        text = ""
        if tx is not None:
            frame = make_cw_text_frame(tx)
            frames = FrameParser().feed(frame)
            if len(frames) != 1 or frames[0].data[:1] != b"\x17":
                raise ValueError("unexpected virtual CI-V frame")
            text = frames[0].data[1:].decode("ascii")
            entry["civ_hex"] = frame.hex()
        tx_blocks = blocks_for(text)
        if tx is not None:
            path = self.out / f"{step:02d}_tx.wav"
            save_pcm(path, b"".join(tx_blocks))
            entry["tx_wav"] = path.name
        started = time.monotonic()
        send(self.proc.stdin.write, self.proc.stdin.flush, tx_blocks, self.speed,
             before_block=lambda: self.on_pcm_block("TX"))
        self.on_tx_audio_finished()
        sent = time.monotonic()
        burst = receive(self._read)
        decoded = decode_samples([v[0]/32768 for v in struct.iter_unpack("<h",burst.pcm)], RATE, TONE)
        path = self.out / f"{step:02d}_rx.wav"
        save_pcm(path, burst.pcm)
        entry.update(rx_wav=path.name, decoded_rx=decoded.text,
                     estimated_wpm=decoded.estimated_wpm, rx_blocks=burst.blocks,
                     signal_seen=burst.signal_seen, tx_audio_ms=len(tx_blocks)*BLOCK_MS,
                     rx_audio_ms=burst.blocks*BLOCK_MS,
                     rx_first_signal_ms=None if burst.first_signal_s is None else round(burst.first_signal_s*1000),
                     rx_end_wait_ms=round(burst.finished_s*1000),
                     decision_after_rx_ms=round((time.monotonic()-sent-burst.finished_s)*1000),
                     turn_wall_ms=round((time.monotonic()-started)*1000))
        return decoded.text

    def run(self):
        # stderr goes to disk; no deadlock on a full stderr pipe.
        with (self.out/"peer.stderr.txt").open("wb") as error:
            self.proc = subprocess.Popen(
                [sys.executable,"-m","cwcontest.virtual_stream","--peer",
                 "--mode",self.mode,"--scenario",self.scenario,"--speed",str(self.speed)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=error, bufsize=0)
            reader = threading.Thread(target=self._reader, daemon=True)
            reader.start()
            try:
                result = super().run()
            finally:
                self.proc.stdin.close()
                try:
                    self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=2)
                reader.join(timeout=2)
                self.proc.stdout.close()
            # On a normal complete QSO, peer must finish its own schedule.
            # On intentional early abort, peer may receive EOF waiting for TX.
            if result["status"] == "COMPLETE" and self.proc.returncode != 0:
                import json
                result.update(status="ERROR", simulated_preview=None,
                              error="peer failed at completion")
                (self.out/"result.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
            return result

def main():
    import json
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["RUN","SP"], default="SP")
    p.add_argument("--scenario", default="normal")
    p.add_argument("--speed", type=int, choices=[0,1], default=0)
    p.add_argument("--out", type=Path)
    p.add_argument("--peer", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.scenario not in SCENARIOS[a.mode]:
        p.error("invalid scenario for mode")
    if a.peer:
        peer_main(a.mode,a.scenario,a.speed)
        return 0
    if a.out is None:
        p.error("--out required")
    result = StreamLab(a.mode,a.scenario,a.out,a.speed).run()
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if result["status"] == EXPECTED[(a.mode,a.scenario)] else 1

if __name__ == "__main__":
    raise SystemExit(main())
