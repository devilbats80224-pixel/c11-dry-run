"""C11 account start lease call-custody regression; no Docker is contacted."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from runtime_support.paper import a1_supervisor_runtime as runtime


class AccountStartReservation(unittest.TestCase):
    def run_candidate(self, backend):
        return runtime.start_verified_fresh_container(
            install=object(),container_id='a'*64,state_volume='fixture-state',authority_volume='fixture-control',
            state_dir_fd=73,writer_fd=74,authority_fd=75,publisher_fd=76,backend=backend)

    def test_gate_recheck_blocks_durable_hold_between_precheck_and_backend(self):
        calls=[]
        @contextmanager
        def guard(control,state,_writer):
            self.assertEqual((control,state),(75,73))
            def recheck():
                raise PermissionError('fixture durable hold created')
            yield recheck
        def planned(**kwargs):
            return kwargs['backend'](('start','a'*64))
        with patch.object(runtime,'_ordinary_root_account_reservation',guard), \
             patch.object(runtime,'_start_verified_fresh_container',planned):
            with self.assertRaisesRegex(PermissionError,'durable hold'):
                self.run_candidate(lambda argv:calls.append(argv))
        self.assertEqual(calls,[])

    def test_root_reservation_spans_real_call_and_postcheck_failure(self):
        calls=[]
        holding=[]
        @contextmanager
        def guard(_control,_state,_writer):
            holding.append(True)
            def recheck():
                self.assertTrue(holding)
                calls.append('check')
                if calls.count('check')==2:
                    raise PermissionError('fixture post-start hold')
            try:
                yield recheck
            finally:
                holding.pop()
        def backend(argv):
            self.assertTrue(holding)
            self.assertEqual(argv,('start','a'*64))
            calls.append('start')
            return b'fixture'
        with patch.object(runtime,'_ordinary_root_account_reservation',guard), \
             patch.object(runtime,'_start_verified_fresh_container',
                          lambda **kwargs:kwargs['backend'](('start','a'*64))):
            with self.assertRaisesRegex(PermissionError,'post-start hold'):
                self.run_candidate(backend)
        self.assertEqual(calls,['check','start','check'])
        self.assertEqual(holding,[])

    def test_same_native_control_inode_and_real_root_lease_cover_backend(self):
        import operational_writer_reservation as native
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            install=root/'owner'; install.mkdir(mode=0o700)
            registry=install/'operational-account-holds'; registry.mkdir(mode=0o700)
            state=root/'state'; state.mkdir(mode=0o700)
            state_fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
            alias_fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
            account=os.fstat(state_fd)
            key=f'{account.st_dev:x}-{account.st_ino:x}'
            control=registry/key; control.mkdir(mode=0o750); control.chmod(0o750)
            foreign=root/'foreign-control'; foreign.mkdir(mode=0o750); foreign.chmod(0o750)
            authority=os.open(control,os.O_RDONLY|os.O_DIRECTORY)
            wrong_authority=os.open(foreign,os.O_RDONLY|os.O_DIRECTORY)
            canonical=state/'c11-paper.writer.lock'; canonical.touch(mode=0o600)
            writer=os.open(canonical,os.O_RDONLY)
            lock=control/'account-transition.lock'; lock.touch(mode=0o440)
            rival=os.open(lock,os.O_RDONLY)
            profile=control/'account-reservation.json'; profile.touch(mode=0o440)
            pinfile=registry/(key+'.sha256'); pinfile.touch(mode=0o600)
            def ident(st):
                return [st.st_dev,st.st_ino]
            claim=dict(schema='C11_SHARED_ACCOUNT_RESERVATION_V1',state=ident(account),
                       control=ident(control.stat()),reservation=ident(lock.stat()),writer=ident(canonical.stat()))
            raw=json.dumps(claim,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
            profile.chmod(0o600); profile.write_bytes(raw); profile.chmod(0o440)
            pin=sha256(raw).hexdigest()
            pinfile.write_text(pin)
            real_fstat=os.fstat
            known={tuple(ident(control.stat())),tuple(ident(lock.stat())),tuple(ident(profile.stat()))}
            def fake_owner(fd):
                x=real_fstat(fd); inode=ident(x)
                uid,gid=(1000,2000) if inode==claim['writer'] else (0,(2000 if tuple(inode) in known else 0))
                return SimpleNamespace(st_uid=uid,st_gid=gid,st_mode=x.st_mode,st_nlink=x.st_nlink,
                    st_size=x.st_size,st_dev=x.st_dev,st_ino=x.st_ino,st_mtime_ns=x.st_mtime_ns,
                    st_ctime_ns=x.st_ctime_ns)
            calls=[]
            def backend(argv):
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(rival,fcntl.LOCK_EX|fcntl.LOCK_NB)
                calls.append(argv)
                return b'fixture'
            def planned(**kwargs):
                with native.ordinary_admission(state) as actual:
                    self.assertEqual(actual,tuple(claim['writer']))
                    return kwargs['backend'](('start','a'*64))
            def start(be, authority_fd=authority):
                return runtime.start_verified_fresh_container(install=object(),container_id='a'*64,
                    state_volume='test',authority_volume='test-control',state_dir_fd=alias_fd,
                    writer_fd=writer,authority_fd=authority_fd,publisher_fd=-1,backend=be)
            def fixture_mount(fd, scope):
                # Native Linux mount properties are checked by the installed
                # path; this test changes only metadata/mount discovery.
                self.assertEqual(ident(real_fstat(fd)),scope['control'])
            try:
                with patch.object(runtime,'INSTALL_PATH',install), \
                     patch.object(runtime.os,'geteuid',return_value=0), \
                     patch.object(runtime.os,'fstat',side_effect=fake_owner), \
                     patch.object(native,'CONTROL',str(control)), \
                     patch.object(native,'_mount',side_effect=fixture_mount), \
                     patch.dict(sys.modules,{'stage_pin':SimpleNamespace(ACCOUNT_RESERVATION_SHA=pin)}), \
                     patch.object(runtime,'_start_verified_fresh_container',planned):
                    self.assertEqual(start(backend),b'fixture')
                    self.assertEqual(calls,[('start','a'*64)])
                    fcntl.flock(rival,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with self.assertRaisesRegex(PermissionError,'ACCOUNT_RESERVATION_PENDING'):
                        start(backend)
                    with self.assertRaisesRegex(PermissionError,'ACCOUNT_TRANSITION_RESERVATION_REFUSED'):
                        with native.ordinary_admission(state):
                            self.fail('native acquired while root EX owns its same inode')
                    fcntl.flock(rival,fcntl.LOCK_UN)
                    with self.assertRaisesRegex(PermissionError,'ACCOUNT_RESERVATION_PENDING'):
                        start(backend,wrong_authority)
                    pinfile.write_text('0'*64)
                    with self.assertRaisesRegex(PermissionError,'ACCOUNT_RESERVATION_PENDING'):
                        start(backend)
                    pinfile.write_text(pin)
                    def held_after_precheck(**kwargs):
                        (control/'account-transition.hold').touch(mode=0o600)
                        return kwargs['backend'](('start','a'*64))
                    with patch.object(runtime,'_start_verified_fresh_container',held_after_precheck):
                        with self.assertRaisesRegex(PermissionError,'ACCOUNT_RESERVATION_PENDING'):
                            start(backend)
                    (control/'account-transition.hold').unlink()
                    def swapped_after_precheck(**kwargs):
                        lock.rename(control/'replaced.lock')
                        lock.touch(mode=0o440)
                        return kwargs['backend'](('start','a'*64))
                    with patch.object(runtime,'_start_verified_fresh_container',swapped_after_precheck):
                        with self.assertRaisesRegex(PermissionError,'ACCOUNT_RESERVATION_PENDING'):
                            start(backend)
                    lock.unlink()
                    with self.assertRaises(FileNotFoundError):
                        start(backend)
                    self.assertEqual(calls,[('start','a'*64)])
            finally:
                for fd in (authority,wrong_authority,alias_fd,state_fd,rival,writer):
                    os.close(fd)

    def test_inventory_refuses_foreign_ancestor_and_detached_writer_aliases(self):
        from runtime_support.paper.operational_mount_census import Refused, census
        p,q,f='a'*64,'b'*64,'c'*64
        protected=frozenset(((1,33),(1,34),(1,35),(1,36)))
        exact=frozenset((p,q,f))
        mount=dict(target='/c11-paper',rw=True,direct=(1,33),impact=protected)
        old=dict(cid=p,status='exited',pid=0,restart='no',mounts=(mount,))
        candidate=dict(cid=q,status='created',pid=0,restart='no',mounts=(mount,))
        foreign=dict(cid=f,status='exited',pid=0,restart='no',mounts=())
        def verify(rows):
            return census(rows,exact_daemon_ids=exact,predecessor=p,successor=q,state=(1,33),protected=protected)
        self.assertTrue(verify((old,candidate,foreign)))
        bad=(
            (old,candidate),(old,candidate,candidate),
            (old|{'pid':7},candidate,foreign),
            (old|{'restart':'always'},candidate,foreign),
            (old,candidate,foreign|{'mounts':(mount|{'direct':(1,22),'target':'/ancestor'},)}),
            (old,candidate,foreign|{'mounts':(mount|{'direct':(1,34),'target':'/detached-db',
                                              'impact':frozenset({(1,34)})},)}),
        )
        for rows in bad:
            with self.assertRaises(Refused):
                verify(rows)


def load_tests(loader, suite, pattern):
    """Extend the existing required packaged-owner regression, not the runner."""
    from runtime_support import test_a1_ordinary_release_selection
    suite.addTests(loader.loadTestsFromModule(test_a1_ordinary_release_selection))
    from runtime_support import test_a1_ordinary_docker_access
    suite.addTests(loader.loadTestsFromModule(test_a1_ordinary_docker_access))
    return suite
