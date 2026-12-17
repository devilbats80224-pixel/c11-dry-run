"""Synthetic Linux-only preflight/installer: no credential or machine mounts."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from a1_fresh_registry import DENIED, PURPOSE, REGISTRY, initialize, preflight


class A1Registry(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
        self.addCleanup(os.close,self.fd)
        self.args=(self.fd,REGISTRY,PURPOSE)
        self.owner={'_owner':os.getuid()}
        self.db=self.root/REGISTRY

    def fixture_registry_cli(self,operation,*extra):
        applied=subprocess.run([sys.executable,'-I','/ci/a1-fresh-supervise.pyz','--registry-tool',
            operation,'--directory-fd',str(self.fd),'--registry',REGISTRY,'--purpose',PURPOSE,*extra],
            pass_fds=(self.fd,),capture_output=True,text=True,timeout=3)
        self.assertEqual(applied.returncode,0,applied.stderr)
        return json.loads(applied.stdout)

    def test_exact_new_registry_idempotent_and_socket_readonly(self):
        packaged=os.environ.get('C11_TEST_A1_SUPERVISOR_ROOT')=='1'
        result=self.fixture_registry_cli('initialize') if packaged else initialize(*self.args,**self.owner)
        self.assertEqual(result['state'],'A1_FRESH_REGISTRY_CREATED')
        self.assertEqual(result['consumed_count'],0)
        before=self.db.stat()
        with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as endpoint:
            endpoint.bind(str(self.root/'policy.sock'))
            (self.root/'policy.sock').chmod(0o600)
            actual=(self.fixture_registry_cli('preflight','--policy-socket','policy.sock') if packaged
                    else preflight(*self.args,'policy.sock',**self.owner))
        self.assertEqual(actual['state'],'A1_FRESH_REGISTRY_SOCKET_CHECKED_NOT_AUTHORIZED')
        self.assertEqual(actual['registry_inode'],before.st_ino)
        self.assertEqual(initialize(*self.args,**self.owner)['state'],'A1_FRESH_REGISTRY_ALREADY_PRESENT')
        self.assertEqual(before,self.db.stat())
        with sqlite3.connect(self.db) as db:
            db.execute('INSERT INTO spent_fresh_epoch VALUES (?,?,?,?)',('1'*64,'2'*64,'3'*64,'4'*64))
        saved=self.db.read_bytes()
        self.assertEqual(initialize(*self.args,**self.owner)['consumed_count'],1)
        self.assertEqual(self.db.read_bytes(),saved)
        # A trusted registry is host infrastructure, not a physical account.
        # A second appropriately reviewed epoch uses a distinct nonce/volume
        # on the same persistent registry inode; attempting the old target
        # again still fails even with a different nonce.
        with sqlite3.connect(self.db) as db:
            db.execute('INSERT INTO spent_fresh_epoch VALUES (?,?,?,?)',('5'*64,'6'*64,'7'*64,'8'*64))
        with sqlite3.connect(self.db) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('INSERT INTO spent_fresh_epoch VALUES (?,?,?,?)',('9'*64,'a'*64,'3'*64,'b'*64))
        saved=self.db.read_bytes()
        result=initialize(*self.args,**self.owner)
        self.assertEqual((result['consumed_count'],result['registry_inode']),(2,before.st_ino))
        self.assertEqual(self.db.read_bytes(),saved)


    def test_wrong_owner_mode_symlinks_and_hardlinks_never_write(self):
        with self.assertRaisesRegex(PermissionError,DENIED):
            initialize(*self.args,_owner=os.getuid()+1)
        self.root.chmod(0o755)
        with self.assertRaisesRegex(PermissionError,DENIED):
            initialize(*self.args,**self.owner)
        self.root.chmod(0o700)
        with self.assertRaisesRegex(PermissionError,DENIED):
            initialize(self.fd,'../fresh-registry.sqlite',PURPOSE,**self.owner)
        self.db.symlink_to(self.root/'missing')
        with self.assertRaises(OSError):
            initialize(*self.args,**self.owner)
        self.assertTrue(self.db.is_symlink())
        self.db.unlink()
        initialize(*self.args,**self.owner)
        alias=self.root/'alias'
        os.link(self.db,alias)
        with self.assertRaisesRegex(PermissionError,DENIED):
            initialize(*self.args,**self.owner)
        alias.unlink()
        self.db.chmod(0o644)
        with self.assertRaisesRegex(PermissionError,DENIED):
            initialize(*self.args,**self.owner)
        self.db.chmod(0o600)
        with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as endpoint:
            endpoint.bind(str(self.root/'policy.sock'))
            (self.root/'policy.sock').chmod(0o666)
            with self.assertRaisesRegex(PermissionError,DENIED):
                preflight(*self.args,'policy.sock',**self.owner)
            alias=(self.root/'alias.sock')
            alias.symlink_to(self.root/'policy.sock')
            with self.assertRaisesRegex(PermissionError,DENIED):
                preflight(*self.args,'alias.sock',**self.owner)

    def test_malformed_and_journal_refused_existing_bytes_preserved(self):
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE unrelated (x TEXT)')
        self.db.chmod(0o600)
        before=self.db.read_bytes()
        with self.assertRaisesRegex(PermissionError,DENIED):
            initialize(*self.args,**self.owner)
        self.assertEqual(before,self.db.read_bytes())
        self.db.unlink()
        (self.root/(REGISTRY+'-wal')).symlink_to(self.root/'missing')
        with self.assertRaisesRegex(PermissionError,DENIED):
            initialize(*self.args,**self.owner)
        self.assertFalse(self.db.exists())

    def test_racing_initializers_publish_at_most_one_inode(self):
        def call(_):
            try:
                return initialize(*self.args,**self.owner)
            except PermissionError:
                return {'state':'refused-during-publish'}
        with ThreadPoolExecutor(max_workers=6) as pool:
            outcomes=list(pool.map(call,range(12)))
        winners=[x for x in outcomes if x['state']=='A1_FRESH_REGISTRY_CREATED']
        self.assertEqual(len(winners),1,outcomes)
        final=initialize(*self.args,**self.owner)
        self.assertEqual(final['registry_inode'],winners[0]['registry_inode'])
        self.assertEqual(list(self.root.iterdir()),[self.db])
