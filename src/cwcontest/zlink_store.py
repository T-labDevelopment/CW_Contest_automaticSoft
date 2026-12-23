"""Durable local outbox and non-destructive Z-Link collection snapshot.

A separate SQLite namespace preserves original contest rows. No automatic import
of old contest logs and no automatic resend of an attempted QSO.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import secrets
import sqlite3

from .contest_store import StoredQSO
from .core import ALLOWED_BANDS, CALL_RE, JST, QSO, _exchange_valid
from .zlink_protocol import WireQSO, ZLinkError

@dataclass(frozen=True)
class ZLinkScope:
    host: str
    port: int
    station: str
    contest: str
    start: datetime
    end: datetime
    pcname: str
    operator: str
    tx: int
    band: str

    def __post_init__(self):
        # Initial pilot: IP literals on IPv4 loopback or RFC1918 only.
        try:
            ip = ipaddress.IPv4Address(self.host)
        except ValueError as exc:
            raise ZLinkError("Specify an IPv4 LAN address") from exc
        if not (ip.is_loopback or any(ip in ipaddress.IPv4Network(n) for n in
                                      ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))):
            raise ZLinkError("Pilot is limited to loopback or private LAN")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ZLinkError("Invalid TCP port")
        if not CALL_RE.fullmatch(self.station) or self.contest not in ALLOWED_BANDS:
            raise ZLinkError("Invalid local station or contest")
        if (self.start.utcoffset() != JST.utcoffset(None)
                or self.end.utcoffset() != JST.utcoffset(None) or self.start >= self.end):
            raise ZLinkError("Specify the exact contest start/end in JST")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,12}", self.pcname):
            raise ZLinkError("PC name must be unique ASCII, at most 12 characters")
        if not CALL_RE.fullmatch(self.operator) or len(self.operator) > 12:
            raise ZLinkError("Specify operator callsign")
        if type(self.tx) is not int or not 0 <= self.tx <= 15:
            raise ZLinkError("Assign a unique TX number (0–15)")
        if self.band not in ALLOWED_BANDS[self.contest]:
            raise ZLinkError("Invalid band for contest")

    @property
    def key(self) -> str:
        # Separate a different event, station, endpoint or client identity.
        encoded = json.dumps([self.host, self.port, self.station, self.contest,
                              self.start.isoformat(), self.end.isoformat(),
                              self.pcname, self.tx], ensure_ascii=True)
        return hashlib.sha256(encoded.encode()).hexdigest()

    def validate_qso(self, q: QSO, *, local: bool = False):
        if (not self.start <= q.time_jst < self.end or
                q.band not in ALLOWED_BANDS[self.contest]):
            raise ZLinkError("QSO outside explicitly selected contest scope")
        if local and (not _exchange_valid(self.contest, q.sent_nr)
                      or not _exchange_valid(self.contest, q.rcvd_nr)):
            raise ZLinkError("Local exchange does not match selected contest")


@dataclass(frozen=True)
class OutboxItem:
    local_id: int
    wire: WireQSO
    status: str


@dataclass(frozen=True)
class CollectionItem:
    wire: WireQSO
    origin: str
    status: str
    local_id: int | None


class ZLinkStore:
    def __init__(self, database_path: Path, scope: ZLinkScope):
        self.database_path = Path(database_path)
        self.scope = scope

    @contextmanager
    def _connection(self):
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.database_path, timeout=5)) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=FULL")
            con.executescript("""
              CREATE TABLE IF NOT EXISTS zlink_outbox (
                scope TEXT NOT NULL, local_id INTEGER NOT NULL, base INTEGER NOT NULL,
                payload TEXT NOT NULL, status TEXT NOT NULL,
                PRIMARY KEY(scope,local_id), UNIQUE(scope,base)
              );
              CREATE TABLE IF NOT EXISTS zlink_snapshot (
                scope TEXT NOT NULL, base INTEGER NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(scope,base)
              );
              CREATE TABLE IF NOT EXISTS zlink_history (
                scope TEXT NOT NULL, base INTEGER NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(scope,base,payload)
              );
            """)
            with con:
                # Serialize queue allocation and state changes within a database.
                con.execute("BEGIN IMMEDIATE")
                yield con

    def queue(self, record: StoredQSO, *, cq: bool) -> OutboxItem:
        """Explicitly stage a durable ledger row. Repeated staging is idempotent."""
        self.scope.validate_qso(record.qso, local=True)
        if record.id <= 0:
            raise ZLinkError("Expected an existing local ledger row ID")
        with self._connection() as con:
            row = con.execute("SELECT payload,status FROM zlink_outbox WHERE scope=? AND local_id=?",
                              (self.scope.key, record.id)).fetchone()
            if row:
                return OutboxItem(record.id, WireQSO.parse(row[0]), row[1])
            # Runtime UUID is not a compatible wire ID. Allocate within zLog's
            # TTSSSSRRCC format; do not reuse a base seen in local or remote history.
            used = {r[0] for r in con.execute(
                "SELECT base FROM zlink_outbox WHERE scope=? UNION "
                "SELECT base FROM zlink_history WHERE scope=?", (self.scope.key, self.scope.key))}
            serial = record.id % 10000
            for offset in range(10000):
                ss = (serial + offset) % 10000
                random_start = secrets.randbelow(100)
                for r in range(100):
                    base = self.scope.tx * 1_000_000 + ss * 100 + (random_start+r) % 100
                    if base and base not in used:
                        break
                else:
                    continue
                break
            else:
                raise ZLinkError("TX QSO ID space exhausted")
            wire = WireQSO.from_local(record.qso, qso_id=base*100, serial=ss,
                                      tx=self.scope.tx, operator=self.scope.operator,
                                      pcname=self.scope.pcname, cq=cq,
                                      frequency_hz=record.frequency_hz)
            con.execute("INSERT INTO zlink_outbox VALUES (?,?,?,?,?)",
                        (self.scope.key, record.id, base, wire.payload(), "PENDING"))
            return OutboxItem(record.id, wire, "PENDING")

    def outbox(self) -> list[OutboxItem]:
        with self._connection() as con:
            rows = con.execute("SELECT local_id,payload,status FROM zlink_outbox WHERE scope=? ORDER BY local_id",
                               (self.scope.key,)).fetchall()
        return [OutboxItem(i, WireQSO.parse(p), s) for i,p,s in rows]

    def begin_attempt(self, item: OutboxItem) -> bool:
        """Persist before sendall. Crash/timeout after this can never cause blind resend."""
        with self._connection() as con:
            return con.execute("UPDATE zlink_outbox SET status='UNCONFIRMED' "
                               "WHERE scope=? AND local_id=? AND payload=? AND status='PENDING'",
                               (self.scope.key, item.local_id, item.wire.payload())).rowcount == 1

    def reconcile(self, remote: dict[int, WireQSO]):
        """Replace only the current cache after a complete readback; retain audit history."""
        for base, wire in remote.items():
            if base != wire.base:
                raise ZLinkError("Invalid remote snapshot key")
            self.scope.validate_qso(wire.qso)
        scope = self.scope.key
        with self._connection() as con:
            con.execute("DELETE FROM zlink_snapshot WHERE scope=?", (scope,))
            for base, wire in remote.items():
                row = (scope, base, wire.payload())
                con.execute("INSERT INTO zlink_snapshot VALUES (?,?,?)", row)
                con.execute("INSERT OR IGNORE INTO zlink_history VALUES (?,?,?)", row)
            for local_id, base, payload, status in con.execute(
                    "SELECT local_id,base,payload,status FROM zlink_outbox WHERE scope=?", (scope,)).fetchall():
                peer = remote.get(base)
                if status == "CONFLICT":
                    continue  # manual resolution required
                new = status
                if peer is not None:
                    # Never treat an unsent local ID collision as confirmation.
                    new = ("CONFIRMED" if status in {"UNCONFIRMED", "CONFIRMED"}
                           and peer.identity == WireQSO.parse(payload).identity else "CONFLICT")
                elif status == "CONFIRMED":
                    new = "CONFLICT"  # deleted/changed on server; keep local copy
                if new != status:
                    con.execute("UPDATE zlink_outbox SET status=? WHERE scope=? AND local_id=?",
                                (new, scope, local_id))

    def collection(self) -> list[CollectionItem]:
        """Last validated server snapshot + explicit local staged data; not live."""
        with self._connection() as con:
            scope = self.scope.key
            remote = {base: WireQSO.parse(p) for base,p in con.execute(
                "SELECT base,payload FROM zlink_snapshot WHERE scope=?", (scope,))}
            locals_ = con.execute("SELECT local_id,payload,status FROM zlink_outbox WHERE scope=?",
                                  (scope,)).fetchall()
        result = []
        for local_id, payload, status in locals_:
            wire = WireQSO.parse(payload)
            if status == "CONFIRMED" and wire.base in remote:
                # Keep server scoring metadata and local provenance, one row.
                wire = remote.pop(wire.base)
            result.append(CollectionItem(wire, "LOCAL", status, local_id))
        result.extend(CollectionItem(wire, "REMOTE", "SNAPSHOT", None)
                      for wire in remote.values())
        return sorted(result, key=lambda row: (row.wire.qso.time_jst, row.wire.id))

    def snapshot_worked(self, band: str, callsign: str) -> bool:
        """Informational only: never a fresh network dupe check for automatic RF."""
        return any(row.wire.qso.completed and row.wire.qso.band == band
                   and row.wire.qso.callsign == callsign.upper() for row in self.collection())
