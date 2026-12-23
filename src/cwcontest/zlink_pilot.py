"""Source CLI for isolated Z-Link integration tests; no automatic RF or logging."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import sys

from .desktop_data import DesktopStorage
from .zlink_client import ZLinkClient
from .zlink_protocol import ZLinkError
from .zlink_store import ZLinkScope, ZLinkStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Z-Link isolated test pilot (not operationally qualified)")
    parser.add_argument("action", choices=["list-local", "stage", "sync", "collection"])
    parser.add_argument("--data-dir", type=Path, required=True,
                        help="Explicit, dedicated test data directory with desktop settings.json")
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--pcname", required=True)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--tx", type=int, required=True)
    parser.add_argument("--local-id", type=int)
    parser.add_argument("--cq", action="store_true", help="QSO was RUN/CQ (otherwise S&P)")
    parser.add_argument("--confirm-test-scope", action="store_true",
                        help="Dedicated test server and matching station/contest/date confirmed")
    parser.add_argument("--allow-unverified-lan", action="store_true")
    parser.add_argument("--upload", action="store_true", help="Explicitly send PENDING rows only")
    args = parser.parse_args(argv)
    try:
        desktop = DesktopStorage(args.data_dir)
        settings = desktop.load_settings().checked()
        if settings.contest_window is None:
            raise ZLinkError("Exact contest window is required")
        start, end = settings.contest_window
        scope = ZLinkScope(args.host, args.port, settings.station_callsign,
                           settings.contest_id, start, end, args.pcname,
                           args.operator, args.tx, settings.band)
        store = ZLinkStore(desktop.ledger.database_path, scope)
        if args.action == "list-local":
            data = [{"local_id": r.id, **asdict(r.qso), "frequency_hz": r.frequency_hz}
                    for r in desktop.list_records(settings)]
        elif args.action == "stage":
            if not args.confirm_test_scope or args.local_id is None:
                raise ZLinkError("Explicit test scope confirmation and --local-id are required")
            record = next((r for r in desktop.list_records(settings) if r.id == args.local_id), None)
            if record is None:
                raise ZLinkError("Local QSO not found in selected contest log")
            item = store.queue(record, cq=args.cq)
            data = {"local_id": item.local_id, "wire_id": item.wire.id, "status": item.status}
        elif args.action == "sync":
            result = ZLinkClient(store, allow_unverified_lan=args.allow_unverified_lan).synchronize(
                scope_confirmed=args.confirm_test_scope, upload=args.upload)
            data = {"snapshot_only": True, **asdict(result)}
        else:
            data = {"snapshot_only": True, "rows": [
                {"local_id": r.local_id, "wire_id": r.wire.id, "origin": r.origin,
                 "status": r.status, "pcname": r.wire.pcname, "operator": r.wire.operator,
                 "frequency_hz": r.wire.frequency_hz, **asdict(r.wire.qso)}
                for r in store.collection()]}
        print(json.dumps(data, default=str, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Z-Link pilot: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
