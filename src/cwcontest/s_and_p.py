"""Receive-only S&P (Search & Pounce) contest QSO state machine.

Only creates short text plans; never opens a serial port, keys a transmitter,
records an on-air QSO, or infers a response that was not actually received.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum, auto
import re

from .core import CALL_RE, JST, QSO
from .contest_number import DEFAULT_CW_RST, format_sent_exchange
from .ic7300 import CIVError, make_cw_text_frame
from .receive_monitor import extract_callsigns
from .qso_session import QSOStateError

_WORDS = re.compile(r"[A-Z0-9/]+")
_CQ_WORDS = {"CQ", "TEST", "DE", "K", "KN", "QRZ"}


class SPState(Enum):
    IDLE = auto()
    READY_TO_CALL = auto()
    WAIT_PICKUP = auto()
    WAIT_EXCHANGE = auto()
    READY_TO_SEND_EXCHANGE = auto()
    WAIT_TU = auto()
    READY_TO_LOG = auto()
    COMPLETE = auto()
    ABORTED = auto()


def cq_station(raw: str) -> str:
    """Parse a *single unambiguous* CQing station from decoded text.

    A broad candidate regex alone can accidentally see NR fields as callsigns;
    this function rejects non-CQ input, mixed stations and incomplete copies.
    """
    tokens = _WORDS.findall(raw.upper())
    if "CQ" not in tokens:
        raise QSOStateError("CQ局の呼出を確認できません")
    candidates = extract_callsigns(" ".join(tokens))
    if len(candidates) != 1:
        raise QSOStateError("CQ局のコールサインを1局に確定できません")
    return candidates[0]


def addressed_to_me(raw: str, my_call: str) -> bool:
    """Require exact received call, not substring match or guessed prefix.

    Other decoded full calls in the same directed response make the pickup
    ambiguous; that frame may be a response to another caller.
    """
    heard = extract_callsigns(raw)
    return bool(heard and set(heard) == {my_call} and my_call in heard)


class SPSession:
    """S&P process: hear CQ -> call -> wait for own call -> exchange -> TU."""

    def __init__(self, my_call: str, my_exchange: str, band: str):
        my_call = my_call.strip().upper()
        my_exchange = my_exchange.strip().upper()
        if not CALL_RE.fullmatch(my_call) or not re.fullmatch(r"[0-9]{2,6}[HMLP]", my_exchange):
            raise QSOStateError("自局設定が不正です")
        self.my_call = my_call
        self.my_exchange = my_exchange
        self.band = band
        self.state = SPState.IDLE
        self.their_call: str | None = None
        self.their_exchange: str | None = None
        self.raw_exchange = ""

    def _expect(self, state: SPState) -> None:
        if self.state != state:
            raise QSOStateError(f"expected {state.name}, got {self.state.name}")

    @staticmethod
    def _tx_plan(message: str) -> str:
        try:
            make_cw_text_frame(message)
        except CIVError as exc:
            raise QSOStateError(str(exc)) from exc
        return message

    def hear_cq(self, decoded: str) -> str:
        self._expect(SPState.IDLE)
        call = cq_station(decoded)
        if call == self.my_call:
            raise QSOStateError("自局のCQを対象にできません")
        self.their_call = call
        self.state = SPState.READY_TO_CALL
        return call

    def call_station(self) -> str:
        self._expect(SPState.READY_TO_CALL)
        message = self._tx_plan(self.my_call)  # no need to transmit RUN's call
        self.state = SPState.WAIT_PICKUP
        return message

    def hear_pickup(self, decoded: str) -> bool:
        self._expect(SPState.WAIT_PICKUP)
        if not addressed_to_me(decoded, self.my_call):
            return False  # not selected by the RUN station; stay listening
        self.state = SPState.WAIT_EXCHANGE
        return True

    def hear_exchange(self, decoded: str) -> None:
        self._expect(SPState.WAIT_EXCHANGE)
        text = decoded.strip().upper().replace(" ", "")
        match = re.fullmatch(r"(?:599|5NN)([0-9]{2,6}[HMLP])", text)
        if not match:
            raise QSOStateError("交換ナンバーが不完全です。NR?等で再送確認が必要です")
        self.their_exchange = match.group(1)
        self.raw_exchange = decoded
        self.state = SPState.READY_TO_SEND_EXCHANGE

    def send_my_exchange(self) -> str:
        self._expect(SPState.READY_TO_SEND_EXCHANGE)
        message = self._tx_plan(format_sent_exchange(self.my_exchange))
        self.state = SPState.WAIT_TU
        return message

    def hear_completion(self, decoded: str) -> bool:
        self._expect(SPState.WAIT_TU)
        tokens = set(_WORDS.findall(decoded.upper()))
        # Keep this conservative for the pilot; actual contest practices vary.
        if not tokens.intersection({"TU", "QSL"}):
            return False
        # Prevent another caller's addressed response from being taken as ours.
        calls = extract_callsigns(decoded)
        if calls and set(calls) != {self.my_call}:
            return False
        self.state = SPState.READY_TO_LOG
        return True

    def preview_qso(self, *, when_jst: datetime, operator_confirmed: bool) -> QSO:
        self._expect(SPState.READY_TO_LOG)
        if not operator_confirmed or when_jst.tzinfo is None or when_jst.utcoffset() != JST.utcoffset(None):
            raise QSOStateError("時刻・オペレーターの完了確認が必要です")
        qso = QSO(when_jst, self.band, "CW", self.their_call,
                  DEFAULT_CW_RST, self.my_exchange, "599", self.their_exchange, True)
        self.state = SPState.COMPLETE
        return qso

    def abort(self):
        self.state = SPState.ABORTED
