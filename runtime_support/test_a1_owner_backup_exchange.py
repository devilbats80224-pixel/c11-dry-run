import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import tarfile
import tempfile
from threading import Thread
import unittest
from runtime_support.paper.a1_fresh_install_bridge import _review_operational_enrollment
from runtime_support.paper.a1_independent_restore_review import NAMES,_review_restore
from runtime_support.paper.a1_owner_backup_exchange import build_archive,canonical,exchange_pair

VOLUME='AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA'
EPOCH='a'*32

class ControllerFixture(unittest.TestCase):
    def test_fresh_lease_held_for_real_backup_duplex_restore_and_reject(self):
        for tamper in (False,True):
            with self.subTest(tamper=tamper),tempfile.TemporaryDirectory() as path:
                top=Path(path);source=top/'state';staging=top/'stage';restored=top/'restore'
                for p in (source,staging,restored):p.mkdir(mode=0o700)
                lock=source/'c11-paper.writer.lock';lock.touch(mode=0o600)
                for n,sql in zip(NAMES,(
                    'CREATE TABLE trades(is_open); INSERT INTO trades VALUES(1); CREATE TABLE orders(ft_is_open);',
                    'CREATE TABLE intents(kind,ref); CREATE TABLE c11_paper_buy_precommit(ref); '
                    'CREATE TABLE c11_route_exit(ref); CREATE TABLE c11_slot_claim(close_ms); '
                    'INSERT INTO c11_slot_claim VALUES(NULL);')):
                    with sqlite3.connect(source/n) as db:db.executescript(sql)
                state=os.open(source,os.O_RDONLY|os.O_DIRECTORY)
                l,r=socket.socketpair()
                result=[];errors=[];approved=[]
                def issuer():
                    try:
                        with l,l.makefile('rb') as incoming,l.makefile('wb') as outgoing:
                            def under(fd):
                                archive,custody=build_archive(source,staging,epoch=EPOCH,lease_fd=fd)
                                return exchange_pair(archive,custody,owner_input=incoming,owner_output=outgoing,
                                         protected_volume_uuid=VOLUME,verify_custody=lambda _received:approved[0])
                            result.append(_review_operational_enrollment(state,under))
                    except BaseException as exc: errors.append(exc)
                thread=Thread(target=issuer,daemon=True);thread.start()
                try:
                    r.settimeout(4)
                    with r.makefile('rb') as pipe:
                        raw=pipe.readline(8193); self.assertTrue(raw,errors); header=json.loads(raw); data=pipe.read(header["bytes"])
                        source_receipt=header["source"];archive=top/'transferred.tar';archive.write_bytes(data)
                        self.assertEqual(hashlib.sha256(data).hexdigest(),source_receipt['archive_sha'])
                        with lock.open('r+b') as competitor:
                            with self.assertRaises(BlockingIOError):fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                        with tarfile.open(archive) as pack:
                            for n in NAMES:
                                with pack.extractfile(n) as packed:(restored/n).write_bytes(packed.read())
                        readback=_review_restore(source,restored,epoch=EPOCH,archive=archive,
                              archive_sha=source_receipt["archive_sha"],
                              expected_live_inodes={k:tuple(v) for k,v in source_receipt["source_inodes"].items()},
                              require_independent_device=False)
                        answer=dict(source_receipt,schema="C11_OWNER_EXTERNAL_RESTORE_PROOF_V1",
                                    volume_uuid=VOLUME,activation_authorized=False)
                        self.assertEqual(readback["held_count"],answer["held_count"])
                        approved.append(hashlib.sha256(canonical(answer)).hexdigest())
                        answer["external_restore_sha"]=approved[0]
                        if tamper:answer["held_count"]=3
                        r.sendall(canonical(answer)+b"\n")
                finally:
                    r.close();thread.join(5);os.close(state)
                self.assertFalse(thread.is_alive())
                if tamper:
                    self.assertEqual(len(errors),1);self.assertIsInstance(errors[0],PermissionError);self.assertFalse(result)
                else:
                    self.assertFalse(errors);self.assertEqual(result[0]["epoch"],EPOCH)
                    self.assertFalse(result[0]["activation_authorized"])
                with lock.open('r+b') as fallback:
                    fcntl.flock(fallback,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with sqlite3.connect((source/NAMES[0]).as_uri()+'?mode=ro',uri=True) as db:
                        self.assertEqual(db.execute('SELECT count(*) FROM trades WHERE is_open=1').fetchone(),(1,))

if __name__=='__main__':unittest.main()
