import fcntl
import os
from pathlib import Path
import sqlite3
import tempfile
from unittest import TestCase

from runtime_support.paper.paper_epoch_admission import Binding, allocate_new


class PaperEpochAdmission(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.binding = Binding("a" * 64, "b" * 64)

    def allocate(self, name, actual=None, root=None):
        return allocate_new(root or self.root, name, installed=self.binding,
                            observed=self.binding if actual is None else actual)

    def test_original_same_binding_allocates_two_empty_simulated_accounts_not_one_per_install(self):
        with self.allocate("one") as one:
            self.assertEqual(one.wallet_usdt, 1000)
            self.assertFalse(one.ledger.exists())
            with sqlite3.connect(one.ledger) as db:
                db.execute("CREATE TABLE decisions(event TEXT)")
                db.execute("INSERT INTO decisions VALUES ('isolated-fixture')")
            previous = one.ledger.read_bytes()
            fd = os.open(one.directory / "writer.lock", os.O_WRONLY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd)
            with self.assertRaises(FileExistsError):
                with self.allocate("one"):
                    self.fail("leased epoch was reopened")
            with self.allocate("two") as two:
                self.assertEqual(two.wallet_usdt, 1000)
                self.assertFalse(two.ledger.exists())
                self.assertNotEqual(one.ledger, two.ledger)
        with self.assertRaises(FileExistsError):
            with self.allocate("one"):
                self.fail("completed epoch was reopened")
        self.assertEqual(one.ledger.read_bytes(), previous)

    def test_rejects_wrong_source_runtime_traversal_symlink_and_shared_root(self):
        for wrong in (Binding("c" * 64, "b" * 64), Binding("a" * 64, "c" * 64)):
            with self.assertRaisesRegex(ValueError, "BINDING_MISMATCH"):
                with self.allocate("one", wrong):
                    self.fail("wrong binding accepted")
        with self.assertRaisesRegex(ValueError, "IDENTIFIER"):
            with self.allocate("../one"):
                self.fail("traversal accepted")
        self.assertEqual(list(self.root.iterdir()), [])
        link = self.root / "symlink"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            with self.allocate("one", root=link):
                self.fail("root symlink opened")
        self.root.chmod(0o755)
        with self.assertRaisesRegex(PermissionError, "NOT_PRIVATE"):
            with self.allocate("one"):
                self.fail("shared root accepted")
