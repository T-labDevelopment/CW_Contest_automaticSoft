"""Optional DeepCW streaming worker. Requires externally installed upstream + ONNX.

Protocol: one JSON object per stdin line. `pcm16_b64` contains contiguous
16-kHz mono little-endian signed PCM frames. The standard upstream Decoder
is kept in memory and receives 3.2-kHz anti-aliased samples every second.
Outputs only committed text fragments. No radio or transmit API is imported.
"""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np


class FirDecimator:
    """Causal low-pass 16k -> 3.2k resampler, preserving block alignment."""

    def __init__(self):
        n = np.arange(63, dtype=np.float64) - 31
        taps = 2 * 1300 / 16000 * np.sinc(2 * 1300 / 16000 * n) * np.hamming(63)
        self.taps = (taps / taps.sum()).astype(np.float32)
        self.history = np.zeros(62, dtype=np.float32)
        self.position = 0

    def process(self, samples: np.ndarray) -> np.ndarray:
        if not len(samples):
            return np.empty(0, dtype=np.float32)
        padded = np.concatenate((self.history, samples))
        filtered = np.convolve(padded, self.taps, mode="valid").astype(np.float32)
        positions = np.arange(len(samples)) + self.position
        self.position += len(samples)
        self.history = padded[-62:]
        return filtered[(positions % 5) == 0]


def load_official_decoder(path: Path):
    spec = importlib.util.spec_from_file_location("upstream_deepcw_decoder", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("DeepCW Python example cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def emit(**payload) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--decoder", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--metadata", type=Path, required=True)
    args = ap.parse_args()
    upstream = load_official_decoder(args.decoder)
    metadata = upstream.load_metadata(args.metadata)
    rate = int(metadata["sample_rate"])
    if rate != 3200:
        raise ValueError(f"This pilot supports the 3200-Hz DeepCW model only; got {rate}")
    decoder = upstream.Decoder(args.model, metadata)
    decimator = FirDecimator()
    audio = np.empty(122 * rate, dtype=np.float32)
    audio_size = 0
    next_step = 2 * rate
    emit(kind="ready", rate=rate)
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            if item.get("reset"):
                decoder.stitcher = upstream.PosteriorStitcher(metadata)
                decoder.transcript = ""
                decimator = FirDecimator()
                audio_size = 0
                next_step = 2 * rate
                emit(kind="reset")
                continue
            if item.get("flush"):
                # Finalize the last partial second and acknowledge that all
                # previously queued blocks were consumed in this same process.
                if audio_size >= int(metadata.get("fft_length", 256)) and hasattr(decoder, "finalize"):
                    tail = decoder.finalize(audio[:audio_size])
                    if tail:
                        emit(kind="text", text=tail, audio_sec=round(audio_size / rate, 3))
                emit(kind="flushed", audio_sec=round(audio_size / rate, 3))
                continue
            raw = base64.b64decode(item["pcm16_b64"], validate=True)
            if len(raw) % 2 or len(raw) > 65536:
                raise ValueError("Invalid PCM payload")
            block = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            new_audio = decimator.process(block)
            audio[audio_size:audio_size + len(new_audio)] = new_audio
            audio_size += len(new_audio)
            while audio_size >= next_step:
                fragment = decoder.step(audio[:next_step], next_step)
                if fragment:
                    emit(kind="text", text=fragment, audio_sec=round(next_step / rate, 3))
                next_step += rate
            # Preserve the ONNX session, rotate the decoder transcript every 2 min.
            # The input window has no unlimited growth in an unattended run.
            if audio_size >= 120 * rate:
                decoder.stitcher = upstream.PosteriorStitcher(metadata)
                decoder.transcript = ""
                decimator = FirDecimator()
                audio_size = 0
                next_step = 2 * rate
                emit(kind="rotated")
        except (ValueError, KeyError, TypeError, base64.binascii.Error) as exc:
            emit(kind="error", detail=str(exc)[:200])
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        emit(kind="fatal", detail=f"{type(exc).__name__}: {str(exc)[:200]}")
        raise SystemExit(1)
