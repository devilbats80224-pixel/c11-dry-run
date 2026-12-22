import os
import stat
import types
import unittest
from hashlib import sha256
from unittest.mock import patch

from binding import canonical
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from operational_writer_transport_receipt import (
    CONTROL_MOUNT, DOMAIN, SCHEMA, ReceiverTransportAttempt, _check_control, verify_writer_transport,
)


class OperationalTransportReceipt(unittest.TestCase):
    def setUp(self):
        self.signer = Ed25519PrivateKey.generate()  # Ephemeral isolated fixture, never installed.
        t = self.signer.public_key().public_bytes_raw()
        self.keys = dict(transport_key=t, expected_transport_key_sha=sha256(t).hexdigest(),
                         release_key=Ed25519PrivateKey.generate().public_key().public_bytes_raw(),
                         policy_key=Ed25519PrivateKey.generate().public_key().public_bytes_raw())
        self.scope = dict(control=[1,11],socket=[1,12],mount=[2,13],ledger=[3,14],writer=[3,15],
            listener_pid=200,listener_start_ticks=300,child_pid=201,child_start_ticks=301,
            install_sha='1'*64,epoch='2'*32,child_cid='a'*64,predecessor_sha='3'*64,
            challenge='4'*64,nonce='5'*64,child_cgroup='/fixture/docker-'+'a'*64+'.scope',
            candidate_image='sha256:'+'6'*64)
        self.row = dict(self.scope,schema=SCHEMA,issuer=self.keys['expected_transport_key_sha'],
                        issued_ms=1000,expires_ms=2000)

    def check(self, row=None, *, domain=DOMAIN, keys=None, now=1200):
        data=canonical(self.row if row is None else row)
        return verify_writer_transport(data,self.signer.sign(domain+data),expected=self.scope,
                                       now_ms=now,**(self.keys if keys is None else keys))

    def test_separate_role_rejects_wrong_domain_scope_signer_and_expiry(self):
        self.assertTrue(self.check())
        for field,value in (
            ('schema','C11_PAPER_STANDING_RELEASE_V1'), ('control',[1,90]),('socket',[1,91]),
            ('writer',[3,99]),('mount',[2,99]),('child_pid',0),('child_pid',202),
            ('child_start_ticks',302),('listener_pid',0),('listener_start_ticks',302),
            ('child_cgroup','/fixture/'+'b'*64),('epoch','7'*32),('nonce','7'*64),
            ('challenge','8'*64),('candidate_image','sha256:'+'9'*64),
        ):
            with self.subTest(field=field,value=value):
                self.assertFalse(self.check(dict(self.row,**{field:value})))
        self.assertFalse(self.check(domain=b''))
        self.assertFalse(self.check(now=2000))
        self.assertFalse(self.check(keys=dict(self.keys,transport_key=self.keys['release_key'])))
        self.assertFalse(self.check(keys=dict(self.keys,expected_transport_key_sha='0'*64)))
        self.assertFalse(self.check(keys=dict(self.keys,policy_key=self.keys['transport_key'])))
        raw=canonical(self.row)
        self.assertFalse(verify_writer_transport(raw,
            Ed25519PrivateKey.generate().sign(DOMAIN+raw),
            expected=self.scope,now_ms=1200,**self.keys))

    def test_control_requires_exact_mount_socket_owner_inode_and_flags(self):
        mount=f'100 20 0:7 / {CONTROL_MOUNT} ro,nosuid,nodev,noexec - tmpfs tmpfs rw'
        def info(mode, uid, gid, device, inode):
            return types.SimpleNamespace(st_mode=mode,st_uid=uid,st_gid=gid,st_dev=device,st_ino=inode)
        root=info(stat.S_IFDIR|0o750,0,2000,1,11)
        sock=info(stat.S_IFSOCK|0o660,0,2000,1,12)
        cases=(
            (mount.replace(' ro,',' rw,'),root,sock,os.ST_RDONLY),
            (mount+'\n'+mount.replace(CONTROL_MOUNT,CONTROL_MOUNT+'/inner'),root,sock,os.ST_RDONLY),
            (mount,root,sock,0),
            (mount,info(stat.S_IFDIR|0o750,1000,2000,1,11),sock,os.ST_RDONLY),
            (mount,info(stat.S_IFDIR|0o770,0,2000,1,11),sock,os.ST_RDONLY),
            (mount,info(stat.S_IFDIR|0o750,0,2000,1,99),sock,os.ST_RDONLY),
            (mount,root,info(stat.S_IFSOCK|0o660,1000,2000,1,12),os.ST_RDONLY),
            (mount,root,info(stat.S_IFSOCK|0o660,0,2000,1,99),os.ST_RDONLY),
            (mount,root,info(stat.S_IFLNK|0o777,0,2000,1,12),os.ST_RDONLY),
        )
        prefix='operational_writer_transport_receipt.os.'
        def check(row,root_stat,sock_stat,flags):
            with patch(prefix+'fstat',return_value=root_stat), \
                 patch(prefix+'fstatvfs',return_value=types.SimpleNamespace(f_flag=flags)), \
                 patch(prefix+'stat',return_value=sock_stat) as st:
                _check_control(13,self.scope,row)
                st.assert_called_once_with('operational-writer.sock',dir_fd=13,follow_symlinks=False)
        check(mount,root,sock,os.ST_RDONLY)
        for index,args in enumerate(cases):
            with self.subTest(index=index), self.assertRaises(PermissionError):
                check(*args)

    def test_receiver_one_attempt_and_immutable_challenge(self):
        expected=dict(self.scope,control=list(self.scope['control']))
        for result in (True,False):
            attempt=ReceiverTransportAttempt(expected=expected,**self.keys)
            expected['control'][1]=88
            with patch('operational_writer_transport_receipt.read_writer_transport',return_value=result) as read:
                self.assertIs(attempt.verify_once(now_ms=1200),result)
                self.assertFalse(attempt.verify_once(now_ms=1201))
                self.assertEqual(read.call_count,1)
                self.assertEqual(read.call_args.kwargs['expected']['control'],[1,11])
            expected['control'][1]=11
