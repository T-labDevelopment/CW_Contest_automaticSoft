"""Interoperable, non-destructive exports for external contest loggers.

These files are *import-ready snapshots*, not proof of insertion into an
external application.  Never modify a logger's private LG8/ZLO/ZLOX files.
CTESTWIN TXT layout: official CTESTWIN FileImport/FileOut help, JST.
zLog: ADIF import (released since zLog 2.9.3.3); import behavior must be tested.
"""
from __future__ import annotations

from datetime import timezone
from decimal import Decimal
import os
from pathlib import Path
import tempfile

from .contest_store import StoredQSO
from .core import LogValidationError

LOGGER_OPTIONS = {"NONE", "CTESTWIN", "ZLOG"}
ADIF_BANDS = {
    "1.9": "160m", "3.5": "80m", "7": "40m", "14": "20m",
    "21": "15m", "28": "10m", "50": "6m", "144": "2m", "430": "70cm",
}


def _completed(records: list[StoredQSO]) -> list[StoredQSO]:
    """Preserve completed duplicates; they belong in the contest record."""
    return [r for r in records if r.qso.completed]


def _frequency_mhz(record: StoredQSO) -> str:
    if record.frequency_hz is None:
        # TXT accepts a band in MHz; never invent an exact dial frequency.
        return record.qso.band
    if record.frequency_hz <= 0:
        raise LogValidationError("記録周波数が正しくありません。")
    return format(Decimal(record.frequency_hz) / 1_000_000, "f").rstrip("0").rstrip(".")


def ctestwin_txt(records: list[StoredQSO]) -> str:
    """CTESTWIN's documented `TXT形式ログファイル` import, date/time in JST.

    YYYY/M/D HH:MM CALL FREQ_MHz CW SENT_RST+EXCHANGE RCVD_RST+EXCHANGE
    Duplicate and completed QSO rows are retained; incomplete rows are not logged.
    """
    lines: list[str] = []
    for record in _completed(records):
        q = record.qso
        if q.mode != "CW":
            raise LogValidationError("CTESTWIN TXT出力はCW交信のみです。")
        if q.time_jst.tzinfo is None or q.time_jst.utcoffset() is None:
            raise LogValidationError("JST日時がありません。")
        date = f"{q.time_jst.year}/{q.time_jst.month}/{q.time_jst.day}"
        lines.append(f"{date} {q.time_jst:%H:%M} {q.callsign} "
                     f"{_frequency_mhz(record)} CW "
                     f"{q.sent_rst}{q.sent_nr} {q.rcvd_rst}{q.rcvd_nr}")
    return "\r\n".join(lines) + ("\r\n" if lines else "")


def _tag(name: str, value: str) -> str:
    # ADIF lengths must count UTF-8 bytes, not Python Unicode characters.
    if any(c in value for c in "<>\r\n"):
        raise LogValidationError(f"ADIF {name}: 使用できない文字が含まれています。")
    return f"<{name}:{len(value.encode('utf-8'))}>{value}"


def adif(records: list[StoredQSO], station_call: str) -> str:
    """ADIF 3 UTF-8 snapshot with full exchange in STX_STRING/SRX_STRING.

    STX/SRX are numeric serial fields in ADIF; for Japanese `11M` exchanges
    their STRING variants are used so the letter is never silently discarded.
    Import capability and scoring behavior of the target logger must be checked.
    """
    header = "".join((
        _tag("ADIF_VER", "3.1.8"),
        _tag("PROGRAMID", "CWAutoContest"),
        _tag("PROGRAMVERSION", "0.9.0"),
        "<EOH>\r\n",
    ))
    rows = [header]
    for record in _completed(records):
        q = record.qso
        if q.band not in ADIF_BANDS or q.mode != "CW":
            raise LogValidationError("ADIF出力のバンドまたはモードが正しくありません。")
        utc = q.time_jst.astimezone(timezone.utc)
        values = [
            ("QSO_DATE", utc.strftime("%Y%m%d")),
            ("TIME_ON", utc.strftime("%H%M%S")),
            ("CALL", q.callsign),
            ("STATION_CALLSIGN", station_call),
            ("BAND", ADIF_BANDS[q.band]),
            ("MODE", "CW"),
            ("RST_SENT", q.sent_rst),
            ("RST_RCVD", q.rcvd_rst),
            ("STX_STRING", q.sent_nr),
            ("SRX_STRING", q.rcvd_nr),
            # CTESTWIN can import the received exchange via this field when
            # configured to read APP_N1MM_EXCHANGE1. It's non-standard.
            ("APP_N1MM_EXCHANGE1", q.rcvd_nr),
        ]
        if record.frequency_hz is not None:
            values.append(("FREQ", _frequency_mhz(record)))
        rows.append("".join(_tag(k, v) for k, v in values) + "<EOR>\r\n")
    return "".join(rows)


def export_text(records: list[StoredQSO], station_call: str, logger: str) -> str:
    if logger == "CTESTWIN":
        return ctestwin_txt(records)
    if logger == "ZLOG":
        return adif(records, station_call)
    raise LogValidationError("未対応の外部ロギングソフトです。")


def export_suffix(logger: str) -> str:
    return {"CTESTWIN": ".txt", "ZLOG": ".adi"}[logger]


def atomic_export(path: Path, contents: str) -> Path:
    """Write a consistent snapshot, not a partial file during re-import."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".log-export-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(contents)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return path
