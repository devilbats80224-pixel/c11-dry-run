"""Test-only durable owner-nonce CAS contract. Never imported by production."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest


def consume_fixture(path, nonce, *, ticket_digest, fresh_digest, fresh_scope_digest):
    """Simulate atomic consumption against a protected, independent fixture authority.

    A real host must authenticate its store and exact filesystem/backup evidence
    before this step; fixture tickets are data, not authorization.
    """
    with closing(sqlite3.connect(path, timeout=2, isolation_level=None)) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.execute('BEGIN IMMEDIATE')
        try:
            row = db.execute(
                'SELECT old_volume, fresh_volume, scope_sha, ticket_sha, consumed '
                'FROM enrollment WHERE nonce = ?', (nonce,)).fetchone()
            if not row or row[0] == fresh_digest or row[1:] != (
                    fresh_digest, fresh_scope_digest, ticket_digest, 0):
                return False
            db.execute('INSERT INTO used_fresh_volumes (volume, nonce) VALUES (?, ?)',
                       (fresh_digest, nonce))
            result = db.execute('UPDATE enrollment SET consumed=1 WHERE nonce=? AND consumed=0', (nonce,))
            if result.rowcount != 1:
                return False
            db.commit()
            return True
        except sqlite3.IntegrityError:
            return False
        finally:
            if db.in_transaction:
                db.rollback()


class NonceContract(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = self.root / 'independent-fixture.sqlite'
        self.old_volume = self.root / 'old-volume-ledger-marker'
        self.old_volume.write_bytes(b'old archive bytes must stay unchanged')
        self.old_hash = hashlib.sha256(self.old_volume.read_bytes()).digest()
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.execute('CREATE TABLE enrollment (nonce TEXT PRIMARY KEY, old_volume TEXT NOT NULL, '
                       'fresh_volume TEXT NOT NULL, scope_sha TEXT NOT NULL, ticket_sha TEXT NOT NULL, '
                       'consumed INTEGER NOT NULL)')
            db.execute('CREATE TABLE used_fresh_volumes (volume TEXT PRIMARY KEY, nonce TEXT NOT NULL UNIQUE)')

    def enroll(self, nonce, old='old-volume', new='new-volume', scope='synthetic-scope', ticket='fixture-ticket'):
        with closing(sqlite3.connect(self.registry)) as db, db:
            db.execute('INSERT INTO enrollment VALUES (?,?,?,?,?,0)', (nonce, old, new, scope, ticket))

    def consume(self, nonce, new='new-volume', scope='synthetic-scope', ticket='fixture-ticket'):
        return consume_fixture(self.registry, nonce, ticket_digest=ticket, fresh_digest=new,
                               fresh_scope_digest=scope)

    def test_wrong_ticket_scope_or_claimed_volume_never_consumes(self):
        self.enroll('authorized')
        self.assertFalse(self.consume('not enrolled'))
        self.assertFalse(self.consume('authorized', ticket='other-ticket'))
        self.assertFalse(self.consume('authorized', scope='resume-scope'))
        self.assertFalse(self.consume('authorized', new='unreviewed-volume'))
        self.assertTrue(self.consume('authorized'))

    def test_old_volume_not_reused_even_if_enrolled_fixture_made_error(self):
        self.enroll('bad', old='shared-volume', new='shared-volume')
        self.assertFalse(self.consume('bad', new='shared-volume'))
        self.assertEqual(hashlib.sha256(self.old_volume.read_bytes()).digest(), self.old_hash)

    def test_atomic_race_allows_only_one_and_cannot_replay_after_close(self):
        self.enroll('single')
        barrier = Barrier(2)
        def compete():
            barrier.wait(timeout=1)
            return self.consume('single')
        with ThreadPoolExecutor(max_workers=2) as pool:
            contenders = [pool.submit(compete) for _ in range(2)]
            self.assertEqual(sorted(f.result(timeout=2) for f in contenders), [False, True])
        self.assertFalse(self.consume('single'))  # new connection after successful commit

    def test_other_ticket_cannot_reuse_fresh_volume_and_does_not_consume_nonce(self):
        self.enroll('first')
        self.enroll('second', ticket='second')
        self.assertTrue(self.consume('first'))
        self.assertFalse(self.consume('second', ticket='second'))
        with closing(sqlite3.connect(self.registry)) as db:
            self.assertEqual(db.execute("SELECT consumed FROM enrollment WHERE nonce='second'").fetchone(), (0,))


if __name__ == '__main__':
    unittest.main()
