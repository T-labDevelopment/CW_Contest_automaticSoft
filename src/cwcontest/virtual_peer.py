"""Independent offline CW station and audio codec. No serial, soundcard or RF I/O."""
import argparse
import math
import struct
import wave
from pathlib import Path
from itertools import groupby

# Independent reference alphabet, not imported from the DUT decoder.
ALPHABET = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/?",
    ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----. -..-. ..--..".split()))
REVERSE = {v: k for k, v in ALPHABET.items()}
RATE, TONE, WPM = 16000, 700, 20
DOT = RATE * 6 // 100  # 60 ms at 20 WPM
LOCAL, REMOTE, OTHER = "T0TEST", "T1TEST", "T2TEST"
LOCAL_NR, REMOTE_NR = "10M", "13P"

def synthesize_pcm(text):
    samples = bytearray()
    def emit(key, units):
        count = DOT * units
        if key:
            samples.extend(b"".join(struct.pack("<h", round(20000 * math.sin(2*math.pi*TONE*i/RATE)))
                                    for i in range(count)))
        else:
            samples.extend(bytes(count*2))
    emit(False, 5)
    for w, word in enumerate(text.split()):
        if w: emit(False, 7)
        for c, char in enumerate(word):
            if c: emit(False, 3)
            for i, symbol in enumerate(ALPHABET[char]):
                if i: emit(False, 1)
                emit(True, 1 if symbol == "." else 3)
    emit(False, 7)
    return bytes(samples)


def save_pcm(path, pcm):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        f.writeframes(pcm)


def write_audio(path, text):
    save_pcm(path, synthesize_pcm(text))

def read_audio(path):
    """Independent fixed-speed amplitude decoder, appropriate for clean test TX."""
    with wave.open(str(path), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getcomptype()) != (1, 2, RATE, "NONE"):
            raise ValueError("unexpected PCM format")
        if f.getnframes() > RATE * 90:
            raise ValueError("audio too long")
        pcm = f.readframes(f.getnframes())
    return decode_pcm_reference(pcm)


def decode_pcm_reference(pcm):
    values = [x[0] for x in struct.iter_unpack("<h", pcm)]
    block = RATE // 100
    flags = [max(map(abs, values[i:i+block]), default=0) > 5000
             for i in range(0, len(values), block)]
    out, symbols = [], ""
    for key, group in groupby(flags):
        units = len(list(group)) / 6
        if key:
            if not (0.5 <= units <= 1.5 or 2.5 <= units <= 3.5):
                raise ValueError("bad CW element timing")
            symbols += "-" if units > 2 else "."
        elif symbols and units >= 2.5:
            out.append(REVERSE[symbols])
            symbols = ""
            if units >= 6: out.append(" ")
    if symbols: out.append(REVERSE[symbols])
    return "".join(out).strip()

def expected_exchange(mode, scenario, step):
    if mode == "RUN":
        expected, answer = [
            (f"CQ TEST {LOCAL} {LOCAL}", REMOTE),
            (f"{REMOTE} 599 {LOCAL_NR}", "5NN " + REMOTE_NR),
            ("TU", ""),
        ][step]
        if scenario == "bad_nr" and step == 1: answer = "5NN 13"
        if scenario == "silence" and step == 0: answer = ""
    else:
        expected, answer = [
            ("", f"CQ TEST {REMOTE} {REMOTE}"),
            (LOCAL, LOCAL),
            ("", "5NN " + REMOTE_NR),
            (f"599 {LOCAL_NR}", "TU"),
        ][step]
        if scenario == "wrong_pickup" and step == 1: answer = OTHER
        if scenario == "silence" and step == 1: answer = ""
        if scenario == "bad_nr" and step == 2: answer = "5NN 13"
        if scenario == "missing_tu" and step == 3: answer = ""
    return expected, answer


def exchange(mode, scenario, step, incoming, outgoing):
    """Peer only emits a response after checking the received *audio*."""
    expected, answer = expected_exchange(mode, scenario, step)
    if bool(incoming) != bool(expected):
        raise ValueError("unexpected presence/absence of transmitted audio")
    if incoming and read_audio(incoming) != expected:
        raise ValueError("peer rejected decoded TX")
    write_audio(outgoing, answer)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["RUN", "SP"])
    p.add_argument("scenario", choices=["normal","silence","wrong_pickup","bad_nr","missing_tu"])
    p.add_argument("step", type=int)
    p.add_argument("out", type=Path)
    p.add_argument("--incoming", type=Path)
    args = p.parse_args()
    exchange(args.mode,args.scenario,args.step,args.incoming,args.out)

if __name__ == "__main__":
    main()
