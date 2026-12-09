"""Virtual audio round-trip for the existing v0.15.0 QSO engines.
No device APIs, real serial ports, RF, SQLite or log export.
"""
from dataclasses import asdict
from datetime import datetime
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from .audio_cw import decode_wav
from .core import JST, _exchange_valid
from .ic7300 import make_cw_text_frame, FrameParser
from .qso_session import Session, QSOStateError
from .receive_monitor import extract_callsigns
from .s_and_p import SPSession
from .virtual_peer import write_audio

# Lab-only synthetic identifiers; not intended for transmission.
LOCAL, LOCAL_NR = "T0TEST", "10M"
SCENARIOS = {"RUN": ("normal", "silence", "bad_nr"),
             "SP": ("normal", "silence", "wrong_pickup", "bad_nr", "missing_tu")}

class VirtualLab:
    def __init__(self, mode, scenario, out):
        if mode not in SCENARIOS or scenario not in SCENARIOS[mode]:
            raise ValueError("unsupported lab scenario")
        self.mode, self.scenario = mode, scenario
        self.out = Path(out).resolve()
        self.out.mkdir(parents=True, exist_ok=False)
        self.trace = []

    def turn(self, step, tx=None):
        entry = {"step": step, "planned_tx": tx, "virtual_only": True}
        rx = self.out / f"{step:02d}_rx.wav"
        args = [sys.executable, "-m", "cwcontest.virtual_peer",
                self.mode, self.scenario, str(step), str(rx)]
        if tx is not None:
            # Exercise existing CI-V framing but route it ONLY into virtual PCM.
            frame = make_cw_text_frame(tx)
            frames = FrameParser().feed(frame)
            if len(frames) != 1 or frames[0].data[:1] != b"\x17":
                raise ValueError("unexpected virtual CI-V frame")
            audio = self.out / f"{step:02d}_tx.wav"
            write_audio(audio, frames[0].data[1:].decode("ascii"))
            entry.update(civ_hex=frame.hex(), tx_wav=audio.name)
            args += ["--incoming", str(audio)]
        self.trace.append(entry)
        started = time.monotonic()
        result = subprocess.run(args, capture_output=True, text=True, timeout=30)
        entry["peer_returncode"] = result.returncode
        if result.returncode:
            entry["peer_error"] = result.stderr[-2000:]
            raise RuntimeError("peer rejected TX or failed")
        decoded = decode_wav(str(rx), 700)
        entry.update(rx_wav=rx.name, decoded_rx=decoded.text,
                     estimated_wpm=decoded.estimated_wpm,
                     processing_ms=round((time.monotonic()-started)*1000))
        return decoded.text

    def run_qso(self):
        now = datetime.now(JST)
        if self.mode == "RUN":
            s = Session(LOCAL, LOCAL_NR, "7")
            calls = extract_callsigns(self.turn(0, s.begin_cq()))
            if len(calls) != 1 or calls[0] == LOCAL:
                return "WAIT_CALL", None
            s.receive_call(calls[0], raw=calls[0], confidence=0.0)
            text = self.turn(1, s.approve_call())
            try:
                s.receive_exchange(text, confidence=0.0)
            except QSOStateError:
                return "WAIT_EXCHANGE", None
            if not _exchange_valid("ALL_JA", s.their_exchange):
                return "WAIT_EXCHANGE", None
            self.turn(2, s.approve_exchange())
            # Peer independently accepted the actual final audio.
            s.confirm_ack_finished()
            return "COMPLETE", s.commit(when_jst=now, operator_confirmed=True)
        s = SPSession(LOCAL, LOCAL_NR, "7")
        try:
            s.hear_cq(self.turn(0))
        except QSOStateError:
            return "WAIT_CQ", None
        if not s.hear_pickup(self.turn(1, s.call_station())):
            return "WAIT_PICKUP", None
        try:
            s.hear_exchange(self.turn(2))
        except QSOStateError:
            return "WAIT_EXCHANGE", None
        if not _exchange_valid("ALL_JA", s.their_exchange):
            return "WAIT_EXCHANGE", None
        if not s.hear_completion(self.turn(3, s.send_my_exchange())):
            return "WAIT_TU", None
        return "COMPLETE", s.preview_qso(when_jst=now, operator_confirmed=True)

    def run(self):
        error = None
        preview = None
        try:
            status, qso = self.run_qso()
            if qso is not None:
                preview = asdict(qso)
                preview["time_jst"] = qso.time_jst.isoformat()
        except Exception as exc:
            status, error = "ERROR", str(exc)
        result = {"mode": self.mode, "scenario": self.scenario, "status": status,
                  "virtual_only": True, "rf_enabled": False, "real_log_written": False,
                  "simulated_preview": preview, "trace": self.trace, "error": error}
        (self.out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result

EXPECTED = {
    ("RUN", "normal"): "COMPLETE", ("RUN", "silence"): "WAIT_CALL",
    ("RUN", "bad_nr"): "WAIT_EXCHANGE", ("SP", "normal"): "COMPLETE",
    ("SP", "silence"): "WAIT_PICKUP", ("SP", "wrong_pickup"): "WAIT_PICKUP",
    ("SP", "bad_nr"): "WAIT_EXCHANGE", ("SP", "missing_tu"): "WAIT_TU",
}

def main():
    p = argparse.ArgumentParser(description="Offline virtual CW audio round-trip, RF disabled")
    p.add_argument("--mode", choices=["RUN","SP"], default="SP")
    p.add_argument("--scenario", default="normal")
    p.add_argument("--out", required=True, type=Path, help="new output directory")
    args = p.parse_args()
    lab = VirtualLab(args.mode, args.scenario, args.out)
    result = lab.run()
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if result["status"] == EXPECTED[(args.mode,args.scenario)] else 1

if __name__ == "__main__":
    raise SystemExit(main())
