"""Replay a known 16 kHz mono PCM WAV into the live DeepCW/S&P path; RX only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from cwcontest.deepcw_live import DeepCWLiveConfig
from cwcontest.rx_diagnostics import replay_sp_wav


def main() -> int:
    parser = argparse.ArgumentParser(description="S&P DeepCW WAV replay; never transmits or logs a QSO")
    parser.add_argument("--wav", type=Path, required=True)
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--decoder", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--my-call", required=True)
    parser.add_argument("--my-nr", required=True)
    parser.add_argument("--band", default="7")
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--press-at", type=float, action="append", default=[],
                        help="Simulated manual S&P step in WAV seconds (may be repeated)")
    args = parser.parse_args()
    result = replay_sp_wav(args.wav, DeepCWLiveConfig(args.python, args.decoder, args.model,
                                                      args.metadata), args.my_call, args.my_nr,
                           args.band, args.trace, operator_actions=tuple(args.press_at))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["flushed"] and result["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
