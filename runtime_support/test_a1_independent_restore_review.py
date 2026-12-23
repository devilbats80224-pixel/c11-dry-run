import hashlib
import json
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from runtime_support.paper.a1_independent_restore_review import NAMES, _review_restore as review_restore, _source_read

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
            receipt=root/'RECEIPT.json'
            scope={n:((source/n).stat().st_dev,(source/n).stat().st_ino) for n in NAMES}
            review=dict(schema='C11_PAPER_RESTORE_ARCHIVE_V1',epoch='e'*32,
                        source_inodes=scope,logical_sha256={n:_source_read(source/n)[0] for n in NAMES},
                        backup_sha256={n:hashlib.sha256((restored/n).read_bytes()).hexdigest() for n in NAMES})
            receipt.write_text(json.dumps(review,sort_keys=True,separators=(',',':')))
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
            for bad in (dict(archive_sha='0'*64),
                        dict(expected_live_inodes={n:(1,1) for n in NAMES})):
                with self.subTest(bad=bad),self.assertRaises(PermissionError):
                    review_restore(source,restored,**(args|bad))
            forged=root/'forged.tar'
            receipt.write_text('{}')
            with tarfile.open(forged,'w') as pack:
                for name in NAMES:pack.add(restored/name,arcname=name)
                pack.add(receipt,arcname=receipt.name)
            with self.assertRaises(PermissionError):
                review_restore(source,restored,**(args|dict(archive=forged,archive_sha=hashlib.sha256(forged.read_bytes()).hexdigest())))
            db=sqlite3.connect(source/NAMES[1])
            try:db.executescript("INSERT INTO intents VALUES ('entry',NULL);")
            finally:db.close()
            with self.assertRaises(PermissionError):review_restore(source,restored,**args)

    def test_external_pair_requires_approved_volume_digest_and_same_epoch(self):
        from runtime_support.paper.a1_independent_restore_review import bind_external_restore
        u='AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA'
        source=dict(epoch='b'*32,archive_sha='c'*64,source_inodes={n:[1,j+2] for j,n in enumerate(NAMES)},
                    logical_sha256={n:'f'*64 for n in NAMES},held_count=2)
        ext=dict(source,schema='C11_OWNER_EXTERNAL_RESTORE_PROOF_V1',volume_uuid=u,
                 held_count=2,activation_authorized=False)
        pin=hashlib.sha256(json.dumps(ext,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        ext['external_restore_sha']=pin
        expected=dict(protected_volume_uuid=u,approved_receipt_sha=pin)
        self.assertFalse(bind_external_restore(source,ext,**expected)['activation_authorized'])
        for record,approval in ((ext|dict(epoch='c'*32),expected),
                               (ext|dict(held_count=5),expected),
                               (ext,expected|dict(approved_receipt_sha='0'*64)),
                               (ext,expected|dict(protected_volume_uuid='BBBBBBBB-BBBB-BBBB-BBBB-BBBBBBBBBBBB'))):
            with self.assertRaises(PermissionError):bind_external_restore(source,record,**approval)

if __name__=='__main__':unittest.main()
