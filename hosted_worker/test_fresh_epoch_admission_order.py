"""Fail-closed wiring regression, disposable Linux fixture only."""
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import sys
import unittest

import test_fresh_epoch_readonly

sys.path.insert(0, str(Path(__file__).resolve().parent / "source/c11_worker"))
from fresh_epoch_admission import admit_fresh_epoch


class Admission(unittest.TestCase):
    def setUp(self):
        self.files = test_fresh_epoch_readonly.Validation("test_no_mutation")
        self.addCleanup(self.files.doCleanups)
        self.files.setUp()
        self.old = self.files.root / "old-ledger.backup"
        self.old.write_bytes(b"preserved incumbent history")
        self.old_sha = hashlib.sha256(self.old.read_bytes()).digest()
        self.calls = []
        self.scope = self.files.scope
        self.nonce = "fixture-authorized-once"

    def original_unchanged(self):
        self.assertEqual(self.old_sha, hashlib.sha256(self.old.read_bytes()).digest())

    def attempt(self, *, permit=True, scope=None):
        def authorize():
            self.calls.append("authenticate")
            return permit
        def spend():
            self.calls.append("consume")
            if self.nonce is None:
                return False
            self.nonce = None
            return True
        chosen = self.scope if scope is None else scope
        result = admit_fresh_epoch(self.files.root, self.files.fd, chosen, self.files.old,
                                   authorize=authorize, spend=spend)
        self.original_unchanged()
        return result

    def test_authorized_clean_fixture_consumes_once(self):
        self.assertTrue(self.attempt())
        self.assertFalse(self.attempt())
        self.assertEqual(self.calls, ["authenticate", "consume"] * 2)
        self.original_unchanged()

    def test_unsigned_or_wrong_backup_never_consumes(self):
        self.assertFalse(self.attempt(permit=False))
        self.assertFalse(self.attempt(scope=self.scope | {"old_snapshot_receipt_sha": "bad"}))
        self.assertEqual(self.calls, ["authenticate", "authenticate"])
        self.assertIsNotNone(self.nonce)

    def test_old_closed_trade_in_fresh_volume_never_consumes(self):
        with closing(sqlite3.connect(self.files.ledger)) as db, db:
            db.execute("INSERT INTO trades VALUES (1, 0)")
        self.assertFalse(self.attempt())
        self.assertEqual(self.calls, ["authenticate"])
        self.assertIsNotNone(self.nonce)
        self.original_unchanged()
