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
