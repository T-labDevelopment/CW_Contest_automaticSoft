"""Receive-only S&P live CW text coordinator.

DeepCW produces incremental *committed* text, but this component only builds
candidate/preview states. It never emits CI-V, keys hardware, or writes a QSO.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Callable

from .qso_session import QSOStateError
from .s_and_p import SPSession, SPState, cq_station
from .receive_monitor import extract_callsigns

_END_CQ = re.compile(r"(?:^|\s)(?:K|KN)(?:\s|$)")
_EXCHANGE = re.compile(r"(?:599|5NN)\s*[0-9]{2,6}[HMLP](?![A-Z0-9])")
_TU = re.compile(r"(?:^|\s)(?:TU|QSL)(?:\s|$)")


@dataclass(frozen=True)
class SPStatus:
    state: str
    message: str
    station: str = ""
    tx_preview: str = ""


class SPLiveCoordinator:
    """Stateful wrapper that separates observed text from *manual* TX previews.

    `worked` checks the actual current contest/band. Reset the coordinator on
    frequency, mode, contest, call, audio device or decoding-epoch changes.
    """

    def __init__(self, my_call: str, my_nr: str, band: str,
                 *, worked: Callable[[str], bool] | None = None):
        self.session = SPSession(my_call, my_nr, band)
        self.worked = worked or (lambda call: False)
        self.buffer = ""
        self.last_status = SPStatus("IDLE", "CQ局の受信待ち（送信禁止）")

    def _report(self, message: str, *, tx_preview: str = "") -> SPStatus:
        self.last_status = SPStatus(self.session.state.name, message,
                                    self.session.their_call or "", tx_preview)
        return self.last_status

    def gap(self) -> None:
        """Silence/segment boundary: don't join unrelated stations' messages."""
        self.buffer = ""

    def reset(self, reason: str = "受信条件変更") -> SPStatus:
        self.session.abort()
        self.buffer = ""
        return self._report(reason + "：交信候補を破棄しました")

    def observe(self, committed_text: str) -> SPStatus:
        if self.session.state in (SPState.ABORTED, SPState.COMPLETE):
            return self.last_status
        if not committed_text.strip():
            return self.last_status
        self.buffer = (self.buffer + committed_text.upper())[-320:]
        # Normalise whitespace without removing positions of potential words.
        view = " ".join(self.buffer.split())
        if self.session.state is SPState.IDLE:
            if not _END_CQ.search(view):
                return self._report("CQ局のコールサインを受信中")
            try:
                callsign = cq_station(view)
            except QSOStateError:
                return self._report("CQの局を1局に特定できません（待受継続）")
            if callsign == self.session.my_call or self.worked(callsign):
                self.buffer = ""
                return self._report(f"{callsign}：自局・交信済みのため呼出対象外")
            self.session.hear_cq(view)
            self.buffer = ""
            return self._report(f"{callsign} のCQを確認。模擬呼出の操作待ち")
        if self.session.state is SPState.WAIT_PICKUP:
            # Do not accept a snippet containing some other full call as own pickup.
            calls = extract_callsigns(view)
            if calls and set(calls) != {self.session.my_call}:
                return self._report("相手が別局を指名・混信：自局の呼び返しを待機")
            if self.session.hear_pickup(view):
                return self._consider_exchange(view)
            return self._report("自局のコールサインによる指名待ち")
        if self.session.state is SPState.WAIT_EXCHANGE:
            return self._consider_exchange(view)
        if self.session.state is SPState.WAIT_TU:
            if _TU.search(view) and self.session.hear_completion(view):
                self.buffer = ""
                return self._report("TUを受信。模擬QSO成立候補（未記録・RF送信なし）")
            return self._report("相手局のTU/QSLを待っています")
        return self.last_status

    def _consider_exchange(self, text: str) -> SPStatus:
        # A pickup can include the entire received exchange in the same RX burst.
        match = _EXCHANGE.search(text)
        if match is not None and self.session.state is SPState.WAIT_EXCHANGE:
            try:
                self.session.hear_exchange(match.group())
            except QSOStateError:
                pass
            else:
                self.buffer = ""
                return self._report("相手NRを受信。模擬NR返信の操作待ち")
        return self._report("自局への呼び返し確認。相手の交換ナンバーを待機")

    def simulate_tx_step(self) -> SPStatus:
        """Advance strictly by operator command; *never* transmit to a radio."""
        if self.session.state is SPState.READY_TO_CALL:
            text = self.session.call_station()
            self.buffer = ""
            return self._report("自局コール送信予定。実際の送信は行いません", tx_preview=text)
        if self.session.state is SPState.READY_TO_SEND_EXCHANGE:
            text = self.session.send_my_exchange()
            self.buffer = ""
            return self._report("自局NR送信予定。実際の送信は行いません", tx_preview=text)
        return self._report("この状態では模擬送信を進められません")
