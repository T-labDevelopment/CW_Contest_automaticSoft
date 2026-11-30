"""Offline, no-RF rehearsal of a one-station CW contest QSO.

The simulator deliberately uses real contest rules, the durable worked list,
and the QSO state machine while replacing *all* radio TX/RX with text events.
Its result MUST NEVER be auto-saved as an on-air contact. SQLite may be
initialized for read-only worked-station lookup, but no QSO rows are written.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .candidate_selection import evaluate_candidates
from .contest_radio import RadioState, CONTEST_CW_RANGES, classify_radio
from .core import JST, QSO, _exchange_valid, LogValidationError
from .desktop_data import DesktopSettings, DesktopStorage
from .qso_session import Session
from .receive_monitor import CandidateTracker
from .usb_pilot import is_usb_pilot_settings


@dataclass(frozen=True)
class PilotTrace:
    direction: str  # TX_PLAN, RX_SIM, CHECK, STOP
    message: str


@dataclass(frozen=True)
class PilotResult:
    selected_callsign: str
    radio: RadioState
    preview_qso: QSO
    trace: tuple[PilotTrace, ...]
    simulated_time_jst: datetime


class PilotRejected(LogValidationError):
    """No QSO was saved, and no command was transmitted."""


def simulation_radio_for_band(band: str) -> RadioState:
    """Use only in an explicitly labelled offline test; never as real radio state."""
    if band not in CONTEST_CW_RANGES:
        raise PilotRejected("対応CW帯域が不明です")
    low, high = CONTEST_CW_RANGES[band]
    return classify_radio((low + high) // 2, "CW")


def simulate_qso(settings: DesktopSettings, storage: DesktopStorage, *,
                 decoded_calls: str, decoded_exchange: str,
                 radio: RadioState | None = None,
                 at_jst: datetime | None = None) -> PilotResult:
    """Plan and rehearse a full CQ QSO; no CI-V write and no file modification.

    When radio is omitted, the frequency is an *explicitly simulated* value.
    The test clock can be injected; its default is deliberately within the
    contest window so the operator can rehearse outside contest hours.
    """
    settings = settings.checked()
    if not is_usb_pilot_settings(settings):
        raise PilotRejected("USB直結パイロット設定を選択してください")
    if settings.contest_window is None:
        raise PilotRejected("模擬QSOにはコンテスト開催期間を設定してください")
    start, end = settings.contest_window
    now = at_jst if at_jst is not None else start + min(timedelta(minutes=1), (end-start)/2)
    if now.tzinfo is None or now.utcoffset() != JST.utcoffset(None):
        raise PilotRejected("模擬時刻にはJSTを指定してください")
    if not start <= now < end:
        raise PilotRejected("模擬時刻がコンテスト期間外です")
    current = radio or simulation_radio_for_band(settings.band)
    if not current.eligible_for(settings.contest_id, include_vhf_uhf=True):
        raise PilotRejected("CWモード・コンテスト帯域に適合しません")

    # Select one station; no obligation to decode every caller in a pileup.
    tracker = CandidateTracker()
    tracker.observe(decoded_calls)
    seen = tracker.candidates()
    if not seen:
        raise PilotRejected("有効なコールサイン候補がありません")
    decisions = evaluate_candidates(storage, settings, current,
                                    [call for call, _ in seen], now_jst=now)
    selected = next((decision.callsign for decision in decisions if decision.eligible), None)
    if selected is None:
        raise PilotRejected("候補は全て交信済み、または交信条件を満たしません")

    trace = [PilotTrace("CHECK", f"模擬周波数 {current.frequency_label} / {current.mode}（実機送信なし）")]
    trace.extend(PilotTrace("CHECK", f"{d.callsign}: {d.reason}") for d in decisions)
    session = Session(settings.station_callsign, settings.sent_nr, current.band)
    trace.append(PilotTrace("TX_PLAN", session.begin_cq()))
    trace.append(PilotTrace("RX_SIM", decoded_calls.upper().strip()))
    session.receive_call(selected, raw=decoded_calls, confidence=1.0)  # idealized test input, not DSP confidence
    trace.append(PilotTrace("TX_PLAN", session.approve_call()))
    trace.append(PilotTrace("RX_SIM", decoded_exchange.upper().strip()))
    try:
        session.receive_exchange(decoded_exchange, confidence=1.0)
    except Exception as exc:
        raise PilotRejected(f"受信ナンバーが確定できません: {exc}") from exc
    if not _exchange_valid(settings.contest_id, session.their_exchange):
        raise PilotRejected("コンテストの受信ナンバー形式に適合しません")
    trace.append(PilotTrace("TX_PLAN", session.approve_exchange()))
    # In offline simulation this is a *simulated* acknowledgement completion.
    # A CI-V FB acknowledgement is NOT proof of on-air transmission completion.
    session.confirm_ack_finished()
    preview = session.commit(when_jst=now, operator_confirmed=True)
    trace.append(PilotTrace("STOP", "模擬QSO終了。SQLite・CSV・外部ロガーへの書き込みなし"))
    return PilotResult(selected, current, preview, tuple(trace), now)
