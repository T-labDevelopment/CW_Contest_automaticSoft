"""Opt-in WAV-only DeepCW adapter using an externally installed upstream CLI.

No model, ONNX runtime, or upstream code is bundled with the baseline EXE.
The official example prints transcription to stdout. This module is never
allowed to send CI-V commands or confirm a QSO.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess

from .receive_monitor import ReceiveUpdate


class DeepCWUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class DeepCWConfig:
    python_exe: Path
    decoder_script: Path
    model: Path
    metadata: Path
    timeout_seconds: int = 90

    def checked(self) -> "DeepCWConfig":
        for label, path in (("Python", self.python_exe), ("decode_morse.py", self.decoder_script),
                            ("ONNX", self.model), ("metadata JSON", self.metadata)):
            if not Path(path).is_file():
                raise DeepCWUnavailable(f"{label}が見つかりません: {path}")
        if not 1 <= self.timeout_seconds <= 300:
            raise DeepCWUnavailable("実行タイムアウトは1～300秒です")
        if Path(self.model).suffix.lower() != ".onnx" or Path(self.metadata).suffix.lower() != ".json":
            raise DeepCWUnavailable("モデル/メタデータ拡張子が不正です")
        try:
            metadata = json.loads(Path(self.metadata).read_text(encoding="utf-8"))
            if int(metadata["sample_rate"]) <= 0 or not isinstance(metadata["chars"], list):
                raise ValueError("metadata malformed")
        except (OSError, KeyError, ValueError, TypeError) as exc:
            raise DeepCWUnavailable("DeepCWメタデータを読み取れません") from exc
        return self


def decode_wav_deepcw(wav_path: str | Path, config: DeepCWConfig, *, run=subprocess.run) -> ReceiveUpdate:
    """One WAV test. No default installation, network access, or RF I/O."""
    cfg = config.checked()
    wav = Path(wav_path)
    if not wav.is_file() or wav.suffix.lower() != ".wav":
        raise DeepCWUnavailable("存在するWAVファイルを選択してください")
    args = [str(cfg.python_exe), str(cfg.decoder_script), "--model", str(cfg.model),
            "--metadata", str(cfg.metadata), "--wav", str(wav)]
    try:
        result = run(args, capture_output=True, text=True, timeout=cfg.timeout_seconds, check=False)
    except subprocess.TimeoutExpired as exc:
        raise DeepCWUnavailable("DeepCW復号が時間切れになりました") from exc
    except OSError as exc:
        raise DeepCWUnavailable(f"DeepCWの起動失敗: {exc}") from exc
    if result.returncode != 0:
        # Avoid copying potentially huge stderr or private paths into the UI.
        raise DeepCWUnavailable(f"DeepCW復号に失敗しました（終了コード {result.returncode}）")
    transcription = result.stdout.strip().upper()
    if not transcription or len(transcription) > 16384:
        raise DeepCWUnavailable("DeepCWが有効な文字列を返しませんでした")
    return ReceiveUpdate(text=transcription, origin="DeepCW WAV / 未確認候補")
