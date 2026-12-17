"""Isolated fresh-epoch proof only; not an authorization or startup route."""
from contextlib import closing
import fcntl
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parent / 'source/c11_worker'),
                str(Path(__file__).resolve().parent / 'source/c11_worker/ports')]
from bridge_protocol import Refused
from startup_status import ARCHIVE, LEDGER
from native_position_observer import NativePositionObserver
from fresh_epoch_readonly import verify_fresh_epoch

LOCK = 'c11-paper.writer.lock'


def ident(p):
    s = p.stat()
    return (s.st_dev, s.st_ino)


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


class Validation(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.ledger = self.root / LEDGER
        self.archive = self.root / ARCHIVE
        self.lock = self.root / LOCK
        for p in (self.ledger, self.archive, self.lock):
            p.touch(mode=0o600)
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute('CREATE TABLE trades (id INTEGER, is_open INTEGER)')
            db.execute('CREATE TABLE orders (id INTEGER, ft_is_open INTEGER)')
        NativePositionObserver(self.root, self.ledger).store.db.close()
        self.fd = os.open(self.lock, os.O_RDONLY)
        self.addCleanup(os.close, self.fd)
        fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.old = b'opaque independently verified old backup receipt'
        self.scope = dict(mode='FRESH_PAPER_EPOCH_V1', dry_run=True, wallet_usdt=1000,
                          ledger_identity=ident(self.ledger), lock_identity=ident(self.lock),
                          archive_identity=ident(self.archive), old_snapshot_receipt_sha=hash_bytes(self.old))

    def check(self, scope=None, receipt=None):
        return verify_fresh_epoch(self.root, self.fd, self.scope if scope is None else scope,
                                  self.old if receipt is None else receipt)

    def test_no_mutation(self):
        def snapshot():
            return {p.name: (p.read_bytes(), ident(p), p.stat().st_mtime_ns) for p in self.root.iterdir()}
        original = snapshot()
        self.check()
        self.assertEqual(original, snapshot())

    def test_resume_not_fresh(self):
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_SCOPE'):
            self.check(self.scope | {'mode': 'RESUME'})

    def test_incorrect_account(self):
        for change in ({'wallet_usdt': 1500}, {'dry_run': False}):
            with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_SCOPE'):
                self.check(self.scope | change)

    def test_snapshot_missing_and_mismatch(self):
        for receipt in (b'', b'not the verified archived receipt'):
            with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_OLD_SNAPSHOT'):
                self.check(receipt=receipt)

    def test_nonempty_even_if_closed(self):
        for table in ('orders', 'trades'):
            with closing(sqlite3.connect(self.ledger)) as db, db:
                db.execute(f'INSERT INTO {table} VALUES (1, 0)')
            with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_LEDGER_EMPTY'):
                self.check()
            with closing(sqlite3.connect(self.ledger)) as db, db:
                db.execute(f'DELETE FROM {table}')

    def test_no_old_intents_or_runtime_risk_state_even_if_trades_empty(self):
        for name in ('intents.sqlite', 'paper-evidence.sqlite-wal', 'hard-stop.sqlite',
                     'causal-candles.sqlite-journal', 'docker-observer.sqlite',
                     'observer-native-v4a.sqlite', 'startup.c11.sqlite'):
            wrong = self.root / name
            wrong.touch(mode=0o600)
            try:
                with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_PRIOR_STATE'):
                    self.check()
            finally:
                wrong.unlink()

    def test_only_the_empty_same_public_observer_created_by_a_refused_worker_can_continue(self):
        import json
        from docker_publication import QUERY_SHA,SOURCE
        from fresh_epoch_readonly import verify_fresh_epoch_files
        observer=self.root/"docker-observer.sqlite"
        observer.touch(mode=0o600)
        bound="a"*64
        packed=json.dumps({"publication":bound,"query_sha256":QUERY_SHA},sort_keys=True,separators=(",",":"))
        with closing(sqlite3.connect(observer)) as db, db:
            db.execute("CREATE TABLE source_bucket (source,binding)")
            db.execute("INSERT INTO source_bucket VALUES (?,?)",(SOURCE,packed))
            for name in ("openmarket","openmarket_row","binance_quantity","gaps",
                         "native_position_sample","usd_oi_page","usd_oi_observation"):
                db.execute(f'CREATE TABLE "{name}" (fixture)')
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_PRIOR_STATE'):
            self.check()
        for other in (bound,"b"*64):
            if other==bound:
                snapshot=observer.read_bytes()
                verify_fresh_epoch_files(self.root,self.fd,self.scope,refused_public_binding=other)
                self.assertEqual(observer.read_bytes(),snapshot)
            else:
                with self.assertRaisesRegex(Refused,"C11_FRESH_EPOCH_PRIOR_STATE"):
                    verify_fresh_epoch_files(self.root,self.fd,self.scope,refused_public_binding=other)
        with closing(sqlite3.connect(observer)) as db,db:
            db.execute("INSERT INTO openmarket VALUES (1)")
        with self.assertRaisesRegex(Refused,"C11_FRESH_EPOCH_PRIOR_STATE"):
            verify_fresh_epoch_files(self.root,self.fd,self.scope,refused_public_binding=bound)

    def test_constructor_handoff_accepts_public_only_native_observation_and_zero_runtime_tables(self):
        from atr_er_checkpoint import AtrErCheckpoint
        from causal_bars import CausalBars
        from docker_publication import QUERY_SHA,SOURCE
        from fresh_epoch_readonly import verify_fresh_epoch_files
        from observer_store import ObserverStore
        bound="a"*64
        store=ObserverStore(self.root/"docker-observer.sqlite")
        frame=dict(source=SOURCE,query_sha256=QUERY_SHA,status="FRESH",generation=27,offset=0,page_size=60,
                   received_at="2026-12-17T12:00:00.000Z",lease_until="2026-12-17T12:01:00.000Z",
                   rows=[dict(symbol=f"TEST{i:02d}USDT",native_oi_change_24h_raw=str(60-i)) for i in range(60)])
        from observer_store import ms
        store.openmarket(bound,frame,ms(frame["received_at"])+1000,50000)
        store.db.close()
        causal=CausalBars(self.root/"causal-candles.sqlite")
        AtrErCheckpoint(causal)
        causal.db.close()
        intent=("intents","c11_paper_buy_receipt","c11_paper_buy_precommit","c11_slot_claim",
                "c11_supplement","c11_nw5_proposal","c11_nw5_entry","c11_route_exit")
        for file,tables in (("hard-stop.sqlite",("hard",)),("intents.sqlite",intent)):
            with closing(sqlite3.connect(self.root/file)) as db,db:
                for table in tables:
                    if table=="c11_slot_claim":
                        db.execute("CREATE TABLE c11_slot_claim (slot INTEGER, close_ms INTEGER)")
                    else:
                        db.execute(f'CREATE TABLE "{table}" (fixture)')
                if file=="intents.sqlite":
                    db.execute("CREATE UNIQUE INDEX c11_active_slot\n            ON c11_slot_claim(slot) WHERE close_ms IS NULL")
        for path in self.root.iterdir():path.chmod(0o600)
        def check(**kw):return verify_fresh_epoch_files(self.root,self.fd,self.scope,
                       refused_public_binding=bound,**kw)
        with self.assertRaises(Refused):check()
        snapshot={p.name:p.read_bytes() for p in self.root.iterdir()}
        check(constructor_continuation=True)
        self.assertEqual(snapshot,{p.name:p.read_bytes() for p in self.root.iterdir()})
        for file,sql in (("intents.sqlite","INSERT INTO c11_paper_buy_receipt VALUES (1)"),
                         ("hard-stop.sqlite","INSERT INTO hard VALUES (1)"),
                         ("intents.sqlite","CREATE INDEX unexpected ON c11_slot_claim(slot)"),
                         ("intents.sqlite","DROP INDEX c11_active_slot; CREATE INDEX c11_active_slot ON c11_slot_claim(slot)"),
                         ("docker-observer.sqlite","UPDATE openmarket SET digest='fake'"),
                         ("docker-observer.sqlite","UPDATE openmarket_row SET generation=28 WHERE rank=10"),
                         ("causal-candles.sqlite","INSERT INTO segment VALUES ('FAKE',1,2)")):
            path=self.root/file
            with closing(sqlite3.connect(path)) as db,db:db.executescript(sql)
            with self.assertRaises(Refused):check(constructor_continuation=True)
            path.write_bytes(snapshot[file])

    def test_native_history_identity_requires_empty_store_when_present(self):
        from causal_bars import CausalBars
        path = self.root / 'causal-candles.sqlite'
        CausalBars(path).db.close()
        path.chmod(0o600)
        self.check()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO segment VALUES ('FAKE', 1, 2)")
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_PRIOR_STATE'):
            self.check()

    def test_resume_journal_symlink_must_fail_even_if_dangling(self):
        (self.root / 'intents.sqlite').symlink_to(self.root / 'absent-old-db')
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_PRIOR_STATE'):
            self.check()

    def test_bad_lock_stale_inode(self):
        self.lock.rename(self.root / 'prior')
        self.lock.touch(mode=0o600)
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_IDENTITY'):
            self.check()

    def test_bad_native_binding(self):
        with closing(sqlite3.connect(self.archive)) as db, db:
            db.execute('UPDATE source_bucket SET binding = ?', ('{"ledger":"OLD"}',))
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_OBSERVER_BINDING'):
            self.check()

    def test_stale_ledger_inode(self):
        self.ledger.rename(self.root / 'prior-ledger')
        self.ledger.touch(mode=0o600)
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_IDENTITY'):
            self.check()

    def test_inherited_observation_refused_even_when_ledger_empty(self):
        observer = NativePositionObserver(self.root, self.ledger)
        try:
            observer.observe([], None)
        finally:
            observer.store.db.close()
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_OBSERVER_BINDING'):
            self.check()

    def test_missing_native_table_refused_even_when_empty(self):
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute('DROP TABLE orders')
        with self.assertRaisesRegex(Refused, 'C11_FRESH_EPOCH_LEDGER_EMPTY'):
            self.check()

    def test_stale_archive_sidecar(self):
        (self.root / (ARCHIVE + '-wal')).touch(mode=0o600)
        with self.assertRaisesRegex(Refused, 'C11_STARTUP_PREFLIGHT_ARCHIVE_BUSY'):
            self.check()

    @unittest.skipUnless(os.environ.get('C11_TEST_OFFLINE_NATIVE_LEDGER')=='1',
                         'requires installed Freqtrade base; no network or service')
    def test_native_init_creates_valid_fresh_identity_without_any_service(self):
        from freqtrade.persistence import init_db
        from freqtrade.persistence import Trade

        ledger = self.root / LEDGER
        ledger.unlink()
        (self.root / ARCHIVE).unlink()
        previous = os.umask(0o077)
        try:
            init_db('sqlite:///' + str(ledger))
            NativePositionObserver(self.root, ledger).store.db.close()
        finally:
            os.umask(previous)
        try:
            scope = self.scope | {'ledger_identity': ident(ledger),
                                  'archive_identity': ident(self.root / ARCHIVE)}
            self.assertEqual(len(Trade.get_trades().all()), 0)
            with self.assertRaisesRegex(Refused, 'C11_STARTUP_PREFLIGHT_ARCHIVE_BUSY'):
                self.check(scope)
        finally:
            engine = Trade.session.get_bind()
            Trade.session.remove()
            engine.dispose()
        # This is a newly created disposable fixture, with its writer lock
        # retained. Never normalize an old ledger or change the verifier to
        # accept a non-quiescent database just to enable the new flow.
        with closing(sqlite3.connect(ledger)) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode').fetchone(), ('wal',))
            self.assertEqual(db.execute('PRAGMA journal_mode = DELETE').fetchone(), ('delete',))
        self.check(scope)


if __name__ == '__main__':
    unittest.main()
