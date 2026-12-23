"""Loopback socket qualification, not a test against the actual Z-Server."""
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
import socketserver
import tempfile
import threading
import unittest

from cwcontest.contest_store import StoredQSO
from cwcontest.core import JST, QSO
from cwcontest.desktop_data import DesktopSettings, DesktopStorage
from cwcontest.zlink_protocol import FrameReader, WireQSO, ZLinkError, encode_command
from cwcontest.zlink_store import ZLinkScope, ZLinkStore
from cwcontest.zlink_client import ZLinkClient

START = datetime(2026, 4, 25, 21, tzinfo=JST)
END = START + timedelta(hours=24)
Q = QSO(START + timedelta(minutes=10, seconds=1), "7", "CW", "JA2BBB",
        "599", "11M", "599", "20M", True)
GOLDEN = ('ZLOGQSODATA:~46137.881956018519~JA2BBB~11M~20M~599~599~1'
          '~0~2~2~20~""~0~0~1~JA1AAA~""~1~0~0~1~500~0~100010100'
          '~7025.000~0~PC1~0~0~0')


def wire(q=Q, qid=100010100, pc="PC1", tx=1):
    return WireQSO.from_local(q, qso_id=qid, serial=1, tx=tx, operator="JA1AAA",
                              pcname=pc, cq=True, frequency_hz=7025000 if q.band == "7" else None)


class MockServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.rows = {}
        self.commands = []
        self.lock = threading.Lock()
        self.drop_after_put = False
        self.drop_without_store = False
        self.incomplete = False
        self.reject_merge = False
        self.extra_id = None

    def server_close(self):
        super().server_close()


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        reader = FrameReader()
        def reply(cmd, arg=""):
            b = encode_command(cmd, arg)
            # Deliberately segment CRLF and payload; real TCP may coalesce.
            self.request.sendall(b[:5])
            self.request.sendall(b[5:-1])
            self.request.sendall(b[-1:])
        while True:
            data = self.request.recv(4096)
            if not data:
                return
            for cmd, arg in reader.feed(data):
                with self.server.lock:
                    self.server.commands.append((cmd,arg))
                    if cmd == "BEGINMERGE":
                        reply("BEGINMERGE-NG" if self.server.reject_merge else "BEGINMERGE-OK")
                    elif cmd == "GETQSOIDS":
                        ids = [w.id for w in self.server.rows.values()]
                        if self.server.extra_id is not None:
                            ids.append(self.server.extra_id)
                        for i in range(0, len(ids), 10):
                            reply("QSOIDS", " ".join(map(str,ids[i:i+10]))+" ")
                        reply("ENDQSOIDS")
                    elif cmd == "GETLOGQSOID":
                        # Model the trailing-space-dependent parser documented upstream.
                        if not arg.endswith(" "):
                            return
                        if not self.server.incomplete:
                            for q in arg.split():
                                reply("PUTLOG", self.server.rows[int(q)//100].payload())
                    elif cmd == "SENDRENEW":
                        reply("RENEW")
                    elif cmd == "PUTQSO":
                        entry = WireQSO.parse(arg)
                        if not self.server.drop_without_store:
                            self.server.rows.setdefault(entry.base, entry)
                        if self.server.drop_after_put or self.server.drop_without_store:
                            return


class CodecTests(unittest.TestCase):
    def test_golden_fields_and_jst_frequency(self):
        result = wire()
        self.assertEqual(result.payload(), GOLDEN)
        self.assertEqual(WireQSO.parse(GOLDEN).qso, Q)
        self.assertEqual(result.frequency_hz, 7025000)
        self.assertEqual(result.base, 1000101)
        self.assertEqual(result.fields[10], '2')
        self.assertEqual(result.fields[18], '1')
        self.assertEqual(encode_command("PUTQSO", GOLDEN),
                         ("#ZLOG# PUTQSO " + GOLDEN + "\r\n").encode("cp932"))

    def test_quoted_memo_cp932_fragmentation(self):
        fields = list(wire().fields)
        fields[17] = '日本語 ~ "備考"'
        value = WireQSO(tuple(fields))
        data = encode_command("PUTLOG", value.payload())
        reader = FrameReader()
        frames = []
        for b in data:
            frames.extend(reader.feed(bytes([b])))
        self.assertEqual(len(frames), 1)
        self.assertEqual(WireQSO.parse(frames[0][1]).fields[17], fields[17])

    def test_fail_invalid_incomplete_and_bad_frame(self):
        for payload in (GOLDEN.replace("~100010100~", "~0~"),
                        GOLDEN.replace("~46137.881956018519~", "~NaN~"),
                        GOLDEN.rsplit("~",1)[0], GOLDEN.replace("~599~", "~oops~"),
                        GOLDEN.replace("~JA2BBB~", "~JA2BBB\n~")):
            with self.assertRaises(ZLinkError):
                WireQSO.parse(payload)
        with self.assertRaises(ZLinkError):
            wire(replace(Q, completed=False))
        with self.assertRaises(ZLinkError):
            FrameReader().feed(b"x"*4097)
        with self.assertRaises(ZLinkError):
            encode_command("PCNAME", "x\r\n#ZLOG# PUTQSO")
        r = FrameReader()
        self.assertEqual(r.feed(b"#ZLOG# ENDQSOIDS\r"), [])
        self.assertEqual(r.feed(b"\n#ZLOG# RENEW\r\n"),
                         [("ENDQSOIDS",""),("RENEW","")])


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.server = MockServer()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def store(self, name="PC1", tx=1, **changes):
        scope = ZLinkScope("127.0.0.1", self.server.server_address[1], "JA1AAA",
                           "ALL_JA", START, END, name, "JA1AAA", tx, "7")
        return ZLinkStore(Path(self.temp.name)/(name+".sqlite3"), replace(scope, **changes))

    def sync(self, store, upload=False):
        return ZLinkClient(store, timeout=3).synchronize(scope_confirmed=True, upload=upload)

    def test_two_clients_share_and_local_ledger_unchanged(self):
        settings = DesktopSettings("JA1AAA", "ALL_JA", "11M", "7",
                                   "2026-04-25 21:00", "2026-04-26 21:00")
        desktop = DesktopStorage(Path(self.temp.name)/"desktop")
        path = desktop.append_qso(settings,Q,frequency_hz=7025000)
        before = path.read_bytes()
        a = ZLinkStore(desktop.ledger.database_path, self.store().scope)
        b = self.store("PC2", 2)
        item = a.queue(desktop.list_records(settings)[0],cq=True)
        self.assertEqual(a.queue(desktop.list_records(settings)[0],cq=True),item)
        self.assertEqual(self.sync(a).pending,1)
        self.assertEqual(self.server.rows,{})
        self.assertEqual(self.sync(a, True).confirmed,1)
        self.assertEqual(len(a.collection()),1)
        self.assertEqual(self.sync(b).remote_count,1)
        self.assertTrue(b.snapshot_worked("7", "JA2BBB"))
        self.assertFalse(b.snapshot_worked("14","JA2BBB"))
        # Actual duplicate is retained as a separate QSO, not ID-deduplicated.
        b.queue(StoredQSO(1, replace(Q,time_jst=Q.time_jst+timedelta(minutes=1)),7025000),cq=False)
        self.assertEqual(self.sync(b,True).confirmed,1)
        self.assertEqual(self.sync(a).remote_count,2)
        self.assertEqual(len(a.collection()),2)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(len(desktop.list_records(settings)),1)
        puts = [cmd for cmd,arg in self.server.commands if cmd == "PUTQSO"]
        self.assertEqual(len(puts),2)

    def test_disconnect_after_store_recover_by_readback(self):
        a = self.store()
        a.queue(StoredQSO(1,Q,7025000),cq=True)
        self.server.drop_after_put = True
        with self.assertRaises(OSError):
            self.sync(a,True)
        self.assertEqual(a.outbox()[0].status,"UNCONFIRMED")
        self.server.drop_after_put = False
        # Reopen after process restart: status persists, no resend.
        a = self.store()
        result = self.sync(a,True)
        self.assertEqual((result.confirmed, result.attempted),(1,0))

    def test_disconnect_without_store_never_blindly_resends(self):
        a = self.store()
        a.queue(StoredQSO(1,Q,7025000),cq=True)
        self.server.drop_without_store = True
        with self.assertRaises(OSError):
            self.sync(a,True)
        self.server.drop_without_store = False
        result = self.sync(self.store(),True)
        self.assertEqual((result.unconfirmed,result.attempted),(1,0))
        self.assertFalse(self.server.rows)

    def test_id_collision_never_overwrites(self):
        a = self.store()
        item = a.queue(StoredQSO(1,Q,7025000),cq=True)
        self.server.rows[item.wire.base]=wire(replace(Q,callsign="JA3CCC"),
                                             qid=item.wire.id)
        result = self.sync(a,True)
        self.assertEqual((result.conflicts,result.attempted),(1,0))
        self.assertEqual(len(a.collection()),2)
        self.assertEqual(self.server.rows[item.wire.base].qso.callsign,"JA3CCC")

    def test_remote_delete_keeps_original_local_and_history(self):
        a = self.store()
        a.queue(StoredQSO(1,Q,7025000),cq=True)
        self.sync(a,True)
        self.server.rows.clear()
        self.assertEqual(self.sync(a,True).conflicts,1)
        self.assertEqual(len(a.collection()),1)
        self.assertEqual(a.outbox()[0].status,"CONFLICT")

    def test_incomplete_snapshot_preserves_last_good_cache(self):
        a = self.store()
        w = wire()
        self.server.rows[w.base]=w
        self.sync(a)
        self.server.incomplete=True
        with self.assertRaises(ZLinkError):
            self.sync(a)
        self.assertEqual(len(a.collection()),1)

    def test_scope_guard_and_merge_rejection_and_id_revision_conflict(self):
        a = self.store()
        with self.assertRaises(ZLinkError):
            ZLinkClient(a).synchronize()
        self.assertEqual(self.server.commands,[])
        self.server.reject_merge=True
        with self.assertRaises(ZLinkError):
            self.sync(a)
        self.server.reject_merge=False
        w = wire()
        self.server.rows[w.base]=w
        self.server.extra_id=w.id+1
        with self.assertRaises(ZLinkError):
            self.sync(a)
        self.assertEqual(a.collection(),[])
        with self.assertRaises(ZLinkError):
            self.store(host="8.8.8.8")
        with self.assertRaises(ZLinkError):
            self.store(start=START+timedelta(days=2))

    def test_other_contest_rejected_without_polluting_collection(self):
        a = self.store()
        w = wire(replace(Q,time_jst=Q.time_jst+timedelta(days=2)))
        self.server.rows[w.base]=w
        with self.assertRaises(ZLinkError):
            self.sync(a)
        self.assertEqual(a.collection(),[])
        with self.assertRaises(ZLinkError):
            a.queue(StoredQSO(1,replace(Q,completed=False),7025000),cq=True)

    def test_inventory_more_than_20_ids(self):
        a = self.store()
        for i in range(25):
            w = wire(replace(Q,time_jst=Q.time_jst+timedelta(seconds=i)),
                     qid=100010100+i*100)
            self.server.rows[w.base]=w
        self.assertEqual(self.sync(a).remote_count,25)
        gets = [arg for cmd,arg in self.server.commands if cmd=="GETLOGQSOID"]
        self.assertEqual([len(g.split()) for g in gets],[20,5])


if __name__ == "__main__":
    unittest.main()
