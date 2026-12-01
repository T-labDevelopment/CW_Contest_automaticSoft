"""JARL CW sent exchange generator. No callsign/QTH lookup or radio I/O.

2026 ALL JA / ACAG rule references in docs/CONTEST_NUMBER_GENERATOR.md.
Entered municipal codes are shape-checked, not validated against active JARL roster.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

from .core import LogValidationError


_VALID_PREFS = set(range(1, 48))
_HOKKAIDO_REGIONS = set(range(101, 115))
# CWコンテストの定型送信レポート。5NNは受信時の599略記として別途許容。
DEFAULT_CW_RST = "599"


def format_sent_exchange(sent_nr: str) -> str:
    """Combine the on-air RST and the location/power NR without storing twice."""
    if not re.fullmatch(r"[0-9]{2,6}[HMLP]", sent_nr):
        raise LogValidationError("コンテストナンバーが不正です。")
    return f"{DEFAULT_CW_RST} {sent_nr}"



def validate_place_code(code: str) -> str:
    """Accept JCC(4), JCG(5), or applicable administrative ward(6)."""
    code = str(code).strip()
    if not re.fullmatch(r"[0-9]{4,6}", code):
        raise LogValidationError("運用地はJCC(4桁)・JCG(5桁)・区番号(6桁)で入力してください。")
    if int(code[:2]) not in _VALID_PREFS:
        raise LogValidationError("運用地コードの都道府県部分が不正です。")
    return code


def derive_area(code: str, override: str = "") -> str:
    """ALL JA geographic code; avoid pretending JCC prefixes resolve Hokkaido regions."""
    code = validate_place_code(code)
    override = str(override).strip()
    prefecture = code[:2]
    if override:
        if not re.fullmatch(r"[0-9]{2,3}", override):
            raise LogValidationError("ALL JA地域番号は2～3桁で指定してください。")
        if prefecture == "01":
            if int(override) not in _HOKKAIDO_REGIONS:
                raise LogValidationError("北海道は地域番号101～114を指定してください。")
        elif override != prefecture and not (prefecture == "10" and override == "48"):
            raise LogValidationError("地域番号が運用地コードと一致しません。")
        return override
    if prefecture == "01":
        raise LogValidationError("北海道はALL JA地域番号101～114の追加入力が必要です。")
    # JCG 10007 = Ogasawara subprefecture, listed separately as 48 by JARL.
    if code == "10007":
        return "48"
    return prefecture


def power_letter(power_w: str, contest_id: str, band: str) -> str:
    try:
        power = Decimal(str(power_w).strip())
    except (InvalidOperation, ValueError):
        raise LogValidationError("送信出力は正の数値（W）で指定してください。") from None
    if not power.is_finite() or power <= 0:
        raise LogValidationError("送信出力は0Wより大きい有限の数値を指定してください。")
    if contest_id not in {"ALL_JA", "ACAG"}:
        raise LogValidationError("コンテスト種別が不正です。")
    # 50 MHz in ALL JA; 50/144/430 MHz in ACAG (2026).
    threshold = Decimal("20") if band == "50" or (contest_id == "ACAG" and band in {"144", "430"}) else Decimal("10")
    if power <= Decimal("5"):
        return "P"
    if power <= threshold:
        return "L"
    if power <= Decimal("100"):
        return "M"
    return "H"


def generate_sent_nr(contest_id: str, band: str, place_code: str,
                     power_w: str, area_override: str = "") -> str:
    place = validate_place_code(place_code)
    if contest_id == "ALL_JA":
        if band not in {"1.9", "3.5", "7", "14", "21", "28", "50"}:
            raise LogValidationError("ALL JAの使用バンドではありません。")
        location = derive_area(place, area_override)
    elif contest_id == "ACAG":
        if band not in {"1.9", "3.5", "7", "14", "21", "28", "50", "144", "430"}:
            raise LogValidationError("全市全郡の現行対応バンドではありません。")
        location = place
    else:
        raise LogValidationError("未対応のコンテストです。")
    return location + power_letter(power_w, contest_id, band)
