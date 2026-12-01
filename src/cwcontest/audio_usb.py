"""Windows PCM recording (USB Audio or analog LINE IN) via sounddevice 0.5.6 (optional).

Records only; live self-running on-air QSO control is NOT enabled.
"""
from __future__ import annotations

import wave


def list_devices():
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise RuntimeError("sounddevice==0.5.6 required: pip install '.[audio]'") from exc
    return [(i, str(d['name']), int(d['max_input_channels']))
            for i, d in enumerate(sd.query_devices()) if d['max_input_channels'] > 0]


def capture_wav(out: str, *, device: int, seconds: float = 10.0,
                sample_rate: int = 48000):
    if seconds <= 0 or seconds > 120 or sample_rate not in (16000, 48000):
        raise ValueError("invalid recording duration or sample rate")
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise RuntimeError("sounddevice==0.5.6 required: pip install '.[audio]'") from exc
    # Blocking RawInputStream outputs raw bytes: no data buffers are sent to radio.
    with sd.RawInputStream(device=device, samplerate=sample_rate,
                           channels=1, dtype='int16', blocksize=1024) as stream:
        with wave.open(out, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(sample_rate)
            remaining = int(round(seconds * sample_rate))
            while remaining:
                block, overflow = stream.read(min(1024, remaining))
                if overflow:
                    raise RuntimeError("audio input overflow; recording invalid")
                wav.writeframes(block)
                remaining -= len(block) // 2


class DecimatePCM48To16:
    """Streaming 48-kHz mono s16le -> 16-kHz mono s16le anti-alias FIR.

    Pure-Python fallback for hardware whose Windows input only accepts 48kHz.
    Uses a 31-tap Hamming low-pass at 5 kHz; keeps phase/history per block.
    """

    def __init__(self):
        import math
        self._tail = [0.0] * 30
        self._phase = 0
        n = 31
        fc = 5000 / 48000
        taps = []
        for k in range(n):
            x = k - 15
            sinc = (math.sin(2 * math.pi * fc * x) / (math.pi * x)) if x else 2 * fc
            hamming = 0.54 - 0.46 * math.cos(2 * math.pi * k / (n - 1))
            taps.append(sinc * hamming)
        scale = sum(taps)
        self.taps = tuple(v / scale for v in taps)

    def feed(self, pcm: bytes) -> bytes:
        from array import array
        import sys
        if len(pcm) % 2:
            raise ValueError("PCM must contain full 16-bit samples")
        incoming = array('h')
        incoming.frombytes(pcm)
        if sys.byteorder != 'little':
            incoming.byteswap()
        samples = self._tail + list(incoming)
        result = array('h')
        taps = self.taps
        for i in range(len(incoming)):
            if (self._phase + i) % 3 == 0:
                center = 30 + i
                v = sum(taps[k] * samples[center - k] for k in range(31))
                result.append(max(-32768, min(32767, int(round(v)))))
        self._tail = samples[-30:]
        self._phase = (self._phase + len(incoming)) % 3
        if sys.byteorder != 'little':
            result.byteswap()
        return result.tobytes()


def convert_wav_48k_to_16k(source: str, destination: str) -> None:
    """Convert PCM WAV after capturing at an audio device's fallback rate."""
    with wave.open(source, 'rb') as inp:
        if ((inp.getnchannels(), inp.getsampwidth(), inp.getframerate(), inp.getcomptype())
                != (1, 2, 48000, 'NONE')):
            raise ValueError("48kHz mono 16-bit PCM WAV required")
        with wave.open(destination, 'wb') as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(16000)
            converter = DecimatePCM48To16()
            while True:
                data = inp.readframes(4096)
                if not data:
                    break
                out.writeframes(converter.feed(data))
