"""CLI: PYTHONPATH=src python -m cwcontest audit|export ..."""
import argparse
from pathlib import Path
import sys
from .core import read_config, read_qsos, score_and_audit, jarlelog_r21, excel_csv, LogValidationError


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "desktop":
        from .desktop import main as launch_desktop
        launch_desktop()
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "ic705-pilot":
        import tkinter as tk
        from .ic705_pilot_gui import IC705ReceivePilotWindow
        root = tk.Tk()
        root.withdraw()
        pilot = IC705ReceivePilotWindow(root)
        root.wait_window(pilot.window)
        root.destroy()
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "decode-deepcw":
        from .deepcw_bridge import DeepCWConfig, DeepCWUnavailable, decode_wav_deepcw
        p = argparse.ArgumentParser(description="DeepCW WAV offline test (requires separately installed DeepCW)")
        p.add_argument("command")
        p.add_argument("--python", required=True, dest="python_exe")
        p.add_argument("--script", required=True)
        p.add_argument("--model", required=True)
        p.add_argument("--metadata", required=True)
        p.add_argument("--wav", required=True)
        args = p.parse_args()
        try:
            result = decode_wav_deepcw(args.wav,
                DeepCWConfig(Path(args.python_exe), Path(args.script),
                             Path(args.model), Path(args.metadata)))
            print(result.text)
            print("注意：復号候補であり、交信成立・送信許可ではありません", file=sys.stderr)
            return 0
        except DeepCWUnavailable as exc:
            print(str(exc), file=sys.stderr)
            return 2
    if len(sys.argv) > 1 and sys.argv[1] in {
        "radio-check", "cw-send", "cw-abort", "audio-devices", "audio-record", "decode-wav"
    }:
        from .ic7300_cli import run
        return run(sys.argv[1:])
    p = argparse.ArgumentParser(description="JARL国内CWコンテストログ試作ツール (送受信機能なし)")
    p.add_argument("command", choices=("audit", "export"))
    p.add_argument("--config", required=True)
    p.add_argument("--csv", required=True)
    p.add_argument("--out", default="output")
    p.add_argument("--confirm", action="store_true",
                   help="内容を本人が確認し、宣誓文と署名を付けることに同意した場合に指定")
    args = p.parse_args()
    try:
        config = read_config(args.config)
        audit = score_and_audit(config, read_qsos(args.csv))
    except (LogValidationError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    for k in ("total_qsos", "complete_qsos", "incomplete_qsos", "dupes",
              "points", "multipliers", "total_score"):
        print(f"{k}: {audit[k]}")
    if args.command == "audit":
        print("検証のみ。提出ファイルは作成していません。")
        return 0
    if not args.confirm:
        print("提出ファイル生成には、ログ内容と宣誓・署名を本人が確認した後に --confirm が必要です。", file=sys.stderr)
        return 3
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / (config["station_callsign"].replace("/", "_").lower() + ".em")
    log_path.write_text(jarlelog_r21(config, audit), encoding="utf-8")
    (out / "review.csv").write_text(excel_csv(audit), encoding="utf-8-sig")
    print(f"JARL R2.1ドラフト: {log_path}")
    print(f"ExcelレビューCSV: {out / 'review.csv'}")
    print("※JARL受付システムでの実検証・提出は未実施。自動送信も行いません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
