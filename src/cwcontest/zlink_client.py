"""Explicit, bounded Z-Server TCP synchronization pilot.

No implicit startup connection, no RF integration, no background send. The
caller confirms the server is dedicated to the exact domestic contest scope.
Live zLog/Z-Server compatibility must be qualified before operational use.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import ipaddress
import socket
import time

from .zlink_protocol import BANDS, FrameReader, WireQSO, ZLinkError, encode_command, parse_id
from .zlink_store import ZLinkStore

MAX_RECORDS = 50_000
MUTATING_EVENTS = {"PUTQSO", "EDITQSOTO", "DELQSO", "EXDELQSO", "INSQSO",
                   "INSQSOAT", "PROMPTUPDATE"}


@dataclass(frozen=True)
class SyncResult:
    remote_count: int
    attempted: int
    confirmed: int
    unconfirmed: int
    pending: int
    conflicts: int


class ZLinkClient:
    def __init__(self, store: ZLinkStore, *, timeout: float = 10,
                 allow_unverified_lan: bool = False):
        if not 0 < timeout <= 120:
            raise ZLinkError("Timeout must be 0–120 seconds")
        self.store = store
        self.timeout = timeout
        self.allow_unverified_lan = allow_unverified_lan

    def synchronize(self, *, scope_confirmed: bool = False,
                    upload: bool = False) -> SyncResult:
        if not scope_confirmed:
            raise ZLinkError("Confirm the server's exact contest and station before connecting")
        scope = self.store.scope
        if not ipaddress.IPv4Address(scope.host).is_loopback and not self.allow_unverified_lan:
            raise ZLinkError("Non-loopback plain TCP requires explicit isolated-LAN pilot opt-in")
        attempted = 0
        with socket.create_connection((scope.host, scope.port), timeout=self.timeout) as sock:
            session = _Session(sock, self.timeout)
            session.send("BAND", str(BANDS.index(scope.band)))
            session.send("OPERATOR", scope.operator)
            session.send("PCNAME", scope.pcname)
            snapshot = session.snapshot()
            self.store.reconcile(snapshot)
            if upload:
                for item in self.store.outbox():
                    if item.status != "PENDING":
                        continue
                    # Encode before marking attempt; failure before transmission
                    # is harmless. Persist the uncertain state before network I/O.
                    data = encode_command("PUTQSO", item.wire.payload())
                    if self.store.begin_attempt(item):
                        attempted += 1
                        session.send_bytes(data)
                if attempted:
                    # No success implied by a successful sendall.
                    snapshot = session.snapshot()
                    self.store.reconcile(snapshot)
        statuses = [item.status for item in self.store.outbox()]
        return SyncResult(len(snapshot), attempted, statuses.count("CONFIRMED"),
                          statuses.count("UNCONFIRMED"), statuses.count("PENDING"),
                          statuses.count("CONFLICT"))


class _Session:
    def __init__(self, sock: socket.socket, timeout: float):
        self.sock = sock
        self.timeout = timeout
        self.reader = FrameReader()
        self.frames: deque[tuple[str,str]] = deque()
        self.deadline = time.monotonic() + timeout

    def _remaining(self) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Z-Link operation deadline exceeded")
        return remaining

    def send_bytes(self, data: bytes):
        self.sock.settimeout(self._remaining())
        self.sock.sendall(data)

    def send(self, command: str, payload: str = ""):
        self.send_bytes(encode_command(command, payload))

    def receive(self) -> tuple[str, str]:
        while not self.frames:
            self.sock.settimeout(self._remaining())
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("Z-Server disconnected before synchronization completed")
            self.frames.extend(self.reader.feed(chunk))
        return self.frames.popleft()

    def snapshot(self) -> dict[int, WireQSO]:
        """Get ID inventory, then all rows, verify all full IDs before commit.

        Uses BEGINMERGE/GETQSOIDS/GETLOGQSOID/SENDRENEW from the fixed zLog
        client source. Real server lock/ack behavior still needs verification.
        """
        self.deadline = time.monotonic() + self.timeout
        self.send("BEGINMERGE")
        while True:
            command, payload = self.receive()
            if command == "BEGINMERGE-OK":
                break
            if command == "BEGINMERGE-NG":
                raise ZLinkError("Z-Server rejected merge; retry manually")
            if command in MUTATING_EVENTS:
                # Some broadcast events can be queued before lock acquisition.
                # Subsequent inventory is the source of truth.
                continue
        self.send("GETQSOIDS")
        ids: dict[int,int] = {}
        while True:
            command, payload = self.receive()
            if command == "ENDQSOIDS":
                break
            if command in MUTATING_EVENTS:
                raise ZLinkError("Server changed during inventory; snapshot not committed")
            if command == "QSOIDS":
                for value in payload.split():
                    qid = parse_id(value)
                    base = qid // 100
                    if base in ids and ids[base] != qid:
                        raise ZLinkError("Conflicting QSO revisions in server inventory")
                    ids[base] = qid
                    if len(ids) > MAX_RECORDS:
                        raise ZLinkError("Server inventory exceeds pilot record limit")
        values = list(ids.values())
        for i in range(0, len(values), 20):
            # The upstream parser expects a trailing space after the final ID.
            self.send("GETLOGQSOID", " ".join(map(str, values[i:i+20])) + " ")
        self.send("SENDRENEW")
        rows: dict[int,WireQSO] = {}
        while True:
            command, payload = self.receive()
            if command in MUTATING_EVENTS:
                raise ZLinkError("Server changed during readback; snapshot not committed")
            if command == "RENEW":
                if rows.keys() != ids.keys():
                    raise ZLinkError("Server returned incomplete QSO inventory")
                break
            if command in {"PUTLOG", "PUTLOGEX"}:
                wire = WireQSO.parse(payload)
                if ids.get(wire.base) != wire.id:
                    raise ZLinkError("Server returned QSO not matching inventory")
                if wire.base in rows and rows[wire.base].identity != wire.identity:
                    raise ZLinkError("Duplicate server ID with different exchange")
                rows[wire.base] = wire
        self.send("ENDMERGE")
        return rows
