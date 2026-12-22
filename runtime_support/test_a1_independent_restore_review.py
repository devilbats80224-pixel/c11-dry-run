import hashlib
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from runtime_support.paper.a1_independent_restore_review import NAMES, review_restore

class NativeRestore(unittest.TestCase):
    def test_two_native_backups_verified_and_stale_or_pending_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root); source=root/'source'; restored=root/'restore'
            source.mkdir();restored.mkdir()
            for name,ddl in zip(NAMES,(
              'CREATE TABLE trades(is_open); INSERT INTO trades VALUES (1); CREATE TABLE orders(ft_is_open);',
              """CREATE TABLE intents(kind,ref); CREATE TABLE c11_paper_buy_precommit(ref);
                 CREATE TABLE c11_route_exit(ref); CREATE TABLE c11_slot_claim(close_ms);
                 INSERT INTO c11_slot_claim VALUES(NULL);""")):
                s=sqlite3.connect(source/name);r=sqlite3.connect(restored/name)
                try:
                    s.executescript(ddl);s.backup(r)
                finally:r.close();s.close()
            receipt=root/'RECEIPT.json';receipt.write_text('{}')
            archive=root/'backup.tar'
            with tarfile.open(archive,'w') as pack:
                for name in NAMES:pack.add(restored/name,arcname=name)
                pack.add(receipt,arcname=receipt.name)
            scope={n:((source/n).stat().st_dev,(source/n).stat().st_ino) for n in NAMES}
            args=dict(epoch='e'*32,archive=archive,archive_sha=hashlib.sha256(archive.read_bytes()).hexdigest(),
                      expected_live_inodes=scope,require_independent_device=False)
            result=review_restore(source,restored,**args)
            self.assertEqual(result['held_count'],1)
            self.assertFalse(result['activation_authorized'])
            for bad in (dict(archive_sha='0'*64),dict(require_independent_device=True),
                        dict(expected_live_inodes={n:(1,1) for n in NAMES})):
                with self.subTest(bad=bad),self.assertRaises(PermissionError):
                    review_restore(source,restored,**(args|bad))
            db=sqlite3.connect(source/NAMES[1])
            try:db.executescript("INSERT INTO intents VALUES ('entry',NULL);")
            finally:db.close()
            with self.assertRaises(PermissionError):review_restore(source,restored,**args)

if __name__=='__main__':unittest.main()
