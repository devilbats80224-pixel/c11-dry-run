import hashlib
import json
from types import SimpleNamespace as N
import stat
import unittest
from runtime_support.paper.a1_owner_enrollment_plan import build_plan

def node(inode,uid,gid,mode,typ,nlink=1,size=0):
    return N(st_dev=2064,st_ino=inode,st_uid=uid,st_gid=gid,st_mode=typ|mode,st_nlink=nlink,st_size=size)

class Plan(unittest.TestCase):
    def setUp(self):
        self.args=dict(control=node(1,0,2000,0o750,stat.S_IFDIR),
                       state=node(2,1000,2000,0o700,stat.S_IFDIR),
                       reservation=node(3,0,2000,0o440,stat.S_IFREG),
                       writer=node(4,1000,2000,0o600,stat.S_IFREG),
                       authority=node(1,0,2000,0o750,stat.S_IFDIR),
                       registry_account=node(1,0,2000,0o750,stat.S_IFDIR))
    def test_binding(self):
        result=build_plan(**self.args)
        self.assertEqual(result['key'],'810-2')
        self.assertEqual(hashlib.sha256(result['profile']).hexdigest(),result['sha'])
        self.assertEqual(json.loads(result['profile'])['writer'],[2064,4])
        self.assertFalse(result['activation_authorized'])
    def test_incompatible_physical_binding_and_lock_metadata(self):
        bad=dict(authority=node(7,0,2000,0o750,stat.S_IFDIR),
                 registry_account=node(8,0,2000,0o750,stat.S_IFDIR),
                 reservation=node(3,0,0,0o600,stat.S_IFREG),
                 writer=node(4,1000,2000,0o600,stat.S_IFLNK))
        for k,v in bad.items():
            with self.subTest(k=k),self.assertRaises(PermissionError):
                build_plan(**(self.args|{k:v}))
        switched=node(3,0,2000,0o440,stat.S_IFREG,nlink=2)
        with self.assertRaises(PermissionError):
            build_plan(**(self.args|dict(reservation=switched)))


class InstallFence(unittest.TestCase):
    def test_actual_install_stage_never_reads_while_legacy_holds_writer(self):
        import fcntl
        import tempfile
        from runtime_support.paper.a1_fresh_install_bridge import _review_operational_enrollment
        with tempfile.TemporaryDirectory() as tmp:
            from pathlib import Path
            import os
            p=Path(tmp)/'c11-paper.writer.lock'
            p.touch(mode=0o600)
            state_fd=os.open(tmp,os.O_RDONLY|os.O_DIRECTORY)
            try:
                with p.open('r+b') as old, p.open('r+b') as competitor:
                    fcntl.flock(old,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with self.assertRaisesRegex(PermissionError,'PAPER_OWNER_ENROLLMENT_WRITER_ACTIVE'):
                        _review_operational_enrollment(state_fd, lambda _fd: self.fail('active writer was not fenced'))
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    fcntl.flock(old,fcntl.LOCK_UN)
                    with self.assertRaisesRegex(PermissionError,'PAPER_OWNER_ENROLLMENT_REVIEW_REFUSED'):
                        _review_operational_enrollment(state_fd, lambda _fd: False)
                    def verified(lease):
                        self.assertTrue(os.path.samestat(os.fstat(lease),p.stat()))
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(old,fcntl.LOCK_EX|fcntl.LOCK_NB)
                        return {'activation_authorized':False,'scope':'isolated_fixture'}
                    self.assertEqual(_review_operational_enrollment(state_fd,verified),
                                     {'activation_authorized':False,'scope':'isolated_fixture'})
                    fcntl.flock(old,fcntl.LOCK_EX|fcntl.LOCK_NB)
            finally:os.close(state_fd)

    def test_installer_reads_exact_named_descriptors_under_fence(self):
        from contextlib import ExitStack
        import fcntl
        import os
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from runtime_support.paper.a1_fresh_install_bridge import _build_stopped_owner_enrollment
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as cleanup:
            root=Path(tmp)
            state=root/'state';control=root/'control';state.mkdir();control.mkdir()
            lock=state/'c11-paper.writer.lock';lock.touch()
            reserve=control/'account-transition.lock';reserve.touch()
            wrong=control/'another';wrong.touch()
            def opened(path,flags):
                fd=os.open(path,flags);cleanup.callback(os.close,fd);return fd
            d=dict(state_fd=opened(state,os.O_RDONLY|os.O_DIRECTORY),
                   authority_fd=opened(control,os.O_RDONLY|os.O_DIRECTORY),
                   registry_account_fd=opened(control,os.O_RDONLY|os.O_DIRECTORY),
                   reservation_fd=opened(reserve,os.O_RDONLY),
                   writer_fd=opened(lock,os.O_RDWR))
            rival=opened(lock,os.O_RDWR)
            def exact(**observed):
                self.assertTrue(os.path.samestat(observed['control'],observed['registry_account']))
                self.assertTrue(os.path.samestat(observed['writer'],lock.stat()))
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(rival,fcntl.LOCK_EX|fcntl.LOCK_NB)
                return {'activation_authorized':False}
            with patch('runtime_support.paper.a1_fresh_install_bridge.os.geteuid',return_value=0), \
                 patch('runtime_support.paper.a1_owner_enrollment_plan.build_plan',side_effect=exact) as build:
                self.assertEqual(_build_stopped_owner_enrollment(**d),{'activation_authorized':False})
                with self.assertRaisesRegex(PermissionError,'PAPER_OWNER_ENROLLMENT_FD_REFUSED'):
                    _build_stopped_owner_enrollment(**(d|dict(reservation_fd=opened(wrong,os.O_RDONLY))))
                self.assertEqual(build.call_count,1)

class Overlay(unittest.TestCase):
    def test_actual_stage_producer_binds_only_approved_exact_account(self):
        import os
        from pathlib import Path
        import tempfile
        from runtime_support.paper.a1_supervisor_overlay import stage_reviewed_overlay
        profile=json.dumps(dict(schema="C11_SUPERVISOR_INSTALL_V1",installation_id='a'*64,
                                manifest='b'*64,catalog='c'*64,public_mount=[1,2,1,3],paper_only=True),
                           sort_keys=True,separators=(',',':')).encode()
        stage=f"RUNTIME_SHA={'b'*64!r}\nCATALOG_SHA={'c'*64!r}\nAUTH_SHA=None\n".encode()
        owner_plan=Plan();owner_plan.setUp();account=build_plan(**owner_plan.args)
        def staging(root, data, approval, st=stage):
            fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:
                return stage_reviewed_overlay(out_fd=fd,profile_bytes=profile,
                    approved_profile_sha256=hashlib.sha256(profile).hexdigest(),
                    stage_pin_bytes=st,approved_stage_pin_sha256=hashlib.sha256(st).hexdigest(),
                    account_profile_bytes=data,approved_account_profile_sha256=approval)
            finally:os.close(fd)
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)
            for data,approval,st in ((account['profile'],None,stage),
                    (account['profile']+b' ',account['sha'],stage),
                    (account['profile'],account['sha'],stage+b"ACCOUNT_RESERVATION_SHA='fake'\n"),
                    (account['profile'],account['sha'],stage+b"OPERATIONAL_SELECTED_ROLE='rollback'\n"),
                    (account['profile'],account['sha'],stage+b"OPERATIONAL_SCOPE_SHA='fake'\n")):
                with self.subTest(approval=approval,st=st),self.assertRaises(ValueError):
                    staging(root,data,approval,st)
                self.assertEqual(list(p.iterdir()),[])
            output=staging(root,account['profile'],account['sha'])
            self.assertEqual((p/'account-reservation.json').read_bytes(),account['profile'])
            self.assertIn(f"ACCOUNT_RESERVATION_SHA={account['sha']!r}",(p/'stage_pin.py').read_text())
            self.assertEqual(output['account-reservation.json'],account['sha'])
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(set(staging(root,None,None)),{'stage_pin.py','paper_supervisor_install.json'})
            self.assertNotIn('ACCOUNT_RESERVATION_SHA', (Path(root)/'stage_pin.py').read_text())

class OwnerReview(unittest.TestCase):
    def test_preexisting_root_custody_stale_source_and_alias(self):
        import os
        from pathlib import Path
        import tempfile
        from runtime_support.paper.a1_owner_enrollment_plan import _checked_owner_review as checked_owner_review,_canonical
        key='operational-enrollment-review.json'
        actual=dict(source='a'*40,epoch='1'*32,release_proof_sha='b'*64,
                    base_image='sha256:'+'c'*64,previous_image='sha256:'+'d'*64,
                    previous_cid='e'*64,account_sha='f'*64,backup_restore_sha='2'*64,
                    rollback_image='sha256:'+'d'*64,predecessor_profile_sha='9'*64)
        body=_canonical(dict(actual,purpose="C11_SAME_ACCOUNT_OWNER_ENROLLMENT_REVIEW_V1",
                             issued_ms=10,expires_ms=20))
        with tempfile.TemporaryDirectory() as root:
            directory=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            p=Path(root)/key
            try:
                p.write_bytes(body);p.chmod(0o400)
                self.assertFalse(checked_owner_review(directory,actual=actual,now_ms=12,_owner=os.getuid())['activation_authorized'])
                for k in ('source','epoch','account_sha','backup_restore_sha','base_image'):
                    with self.assertRaises(PermissionError):
                        checked_owner_review(directory,actual=actual|{k:'wrong'},now_ms=12,_owner=os.getuid())
                with self.assertRaises(PermissionError):
                    checked_owner_review(directory,actual=actual,now_ms=20,_owner=os.getuid())
                os.link(p,Path(root)/'duplicate')
                with self.assertRaises(PermissionError):
                    checked_owner_review(directory,actual=actual,now_ms=12,_owner=os.getuid())
            finally:os.close(directory)

    def test_overlay_enters_through_fixed_review_not_caller_pin(self):
        import os
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from runtime_support.paper.a1_owner_enrollment_plan import _canonical, _checked_owner_review as checked_owner_review
        from runtime_support.paper.a1_supervisor_overlay import stage_owner_reviewed_overlay
        source="runtime_support.paper.a1_owner_enrollment_plan.checked_owner_review"
        owner_plan=Plan();owner_plan.setUp();account=build_plan(**owner_plan.args)
        facts=dict(source='a'*40,epoch='1'*32,release_proof_sha='2'*64,
                   base_image='sha256:'+'3'*64,previous_image='sha256:'+'4'*64,
                   previous_cid='5'*64,backup_restore_sha='6'*64,rollback_image='sha256:'+'4'*64,predecessor_profile_sha='9'*64)
        profile=_canonical(dict(schema="C11_SUPERVISOR_INSTALL_V1",installation_id='a'*64,
                                manifest='b'*64,catalog='c'*64,public_mount=[1,2,1,3],paper_only=True))
        pin=f"RUNTIME_SHA={'b'*64!r}\nCATALOG_SHA={'c'*64!r}\nAUTH_SHA=None\n".encode()
        test_owner=os.getuid()
        def fixture_reader(fd,**args):
            return checked_owner_review(fd,_owner=test_owner,**args)
        with tempfile.TemporaryDirectory() as review_dir,tempfile.TemporaryDirectory() as output:
            p=Path(review_dir)/'operational-enrollment-review.json'
            p.write_bytes(_canonical(dict(facts,account_sha=account['sha'],
                purpose="C11_SAME_ACCOUNT_OWNER_ENROLLMENT_REVIEW_V1",issued_ms=10,expires_ms=20)))
            p.chmod(0o400)
            r=os.open(review_dir,os.O_RDONLY|os.O_DIRECTORY);o=os.open(output,os.O_RDONLY|os.O_DIRECTORY)
            kwargs=dict(out_fd=o,review_directory_fd=r,observed_account=account,now_ms=12,
                        profile_bytes=profile,approved_profile_sha256=hashlib.sha256(profile).hexdigest(),
                        stage_pin_bytes=pin,approved_stage_pin_sha256=hashlib.sha256(pin).hexdigest())
            original_fstat=os.fstat
            def reported(fd):
                actual=original_fstat(fd)
                if fd==o:
                    return N(st_mode=actual.st_mode,st_uid=0)
                return actual
            try:
                with patch("runtime_support.paper.a1_supervisor_overlay.os.fstat",side_effect=reported), \
                     patch("runtime_support.paper.a1_supervisor_overlay.os.geteuid",return_value=0), \
                     patch(source,side_effect=fixture_reader):
                    for candidate in (facts|dict(source='c'*40),facts|dict(account_sha=account['sha'])):
                        with self.assertRaises(PermissionError):
                            stage_owner_reviewed_overlay(**kwargs,verified_stage_facts=candidate)
                        self.assertEqual(list(Path(output).iterdir()),[])
                    got=stage_owner_reviewed_overlay(**kwargs,verified_stage_facts=facts)
                    self.assertEqual(got['staged']['account-reservation.json'],account['sha'])
                    self.assertFalse(got['activation_authorized'])
            finally:os.close(r);os.close(o)

    def test_issuer_needs_independent_owner_policy_and_never_reuses_record(self):
        import os
        from pathlib import Path
        import tempfile
        from runtime_support.paper.a1_owner_enrollment_plan import _issue_record as issue_review_from_stopped_owner, _canonical
        facts=dict(source='a'*40,epoch='1'*32,release_proof_sha='2'*64,
                   base_image='sha256:'+'3'*64,previous_image='sha256:'+'4'*64,
                   previous_cid='5'*64,account_sha='f'*64,backup_restore_sha='6'*64,
                   rollback_image='sha256:'+'4'*64,predecessor_profile_sha='9'*64)
        with tempfile.TemporaryDirectory() as approval, tempfile.TemporaryDirectory() as review:
            a=os.open(approval,os.O_RDONLY|os.O_DIRECTORY);r=os.open(review,os.O_RDONLY|os.O_DIRECTORY)
            def issue(**options):
                return issue_review_from_stopped_owner(**(dict(review_directory_fd=r,policy_directory_fd=a,
                     observed=facts,now_ms=12,_owner=os.getuid())|options))
            try:
                with self.assertRaises(FileNotFoundError):issue()
                p=Path(approval)/'approved-operational-release.json'
                p.write_bytes(_canonical(dict(facts,purpose="C11_PROTECTED_OPERATIVE_RELEASE_REVIEW_V1",
                                               issued_ms=10,expires_ms=21)))
                p.chmod(0o400)
                with self.assertRaises(PermissionError):issue(observed=facts|dict(previous_cid='b'*64))
                with self.assertRaises(PermissionError):issue(policy_directory_fd=r)
                with self.assertRaises(PermissionError):issue(now_ms=21)
                self.assertEqual(list(Path(review).iterdir()),[])
                self.assertFalse(issue()['activation_authorized'])
                with self.assertRaises(FileExistsError):issue()
            finally:os.close(a);os.close(r)

    def test_root_issuer_stopped_container_identity_rechecks_inside_writer_fence(self):
        import tempfile
        import os
        import fcntl
        from pathlib import Path
        from unittest.mock import patch
        from runtime_support.paper.a1_fresh_install_bridge import _issue_stopped_owner_review
        cid='a'*64;image='sha256:'+'1'*64
        good=dict(Id=cid,Image=image,State=dict(Running=False,Status='exited',Pid=0),
            HostConfig=dict(RestartPolicy=dict(Name='no')),Config=dict(User='1000:2000'))
        bridge='runtime_support.paper.a1_fresh_install_bridge'
        with tempfile.TemporaryDirectory() as stage:
            state=Path(stage)
            path=state/'c11-paper.writer.lock';path.touch()
            d=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
            with path.open('r+b') as writer,path.open('r+b') as competitor:
                def collect(_):
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    return dict(previous_cid=cid,previous_image=image)
                def execute(rows):
                    with patch(bridge+'.os.geteuid',return_value=0), \
                         patch(bridge+'._call',side_effect=[json.dumps([x]) for x in rows]), \
                         patch(bridge+'._read_installed',return_value=N(worker_image=image,profile_json=b'{}',profile_sha256=hashlib.sha256(b'{}').hexdigest())), \
                         patch(bridge+'._attach_verified_restore',side_effect=lambda observation,_fd:observation), \
                         patch('runtime_support.paper.a1_owner_enrollment_plan.issue_review_from_stopped_owner',
                               return_value={'activation_authorized':False}) as issue:
                        result=_issue_stopped_owner_review(predecessor_cid=cid,state_fd=d,
                            writer_fd=writer.fileno(),review_directory_fd=d,policy_directory_fd=d,
                            now_ms=12,collect_protected_scope=collect)
                    self.assertEqual(issue.call_count,1)
                    return result
                try:
                    self.assertFalse(execute([good,good])['activation_authorized'])
                    active=good|dict(State=dict(Running=True,Status='running',Pid=22))
                    for rows in ([active],[good,active],[good,good|dict(Image='sha256:'+'2'*64)]):
                        with self.assertRaises(PermissionError):execute(rows)
                finally:os.close(d)

    def test_existing_cli_selects_only_fixed_nonactivating_review(self):
        from contextlib import redirect_stdout
        import io
        from unittest.mock import patch
        from runtime_support.paper import a1_fresh_install_bridge as actual
        scope="1"*32
        with patch.object(actual.os,'geteuid',return_value=0), \
             patch.object(actual,'prepare_operational_enrollment',return_value={
                'scope':'PAPER_OWNER_ENROLLMENT_MATCHED','activation_authorized':False}) as prepare, \
             patch.object(actual,'_call',side_effect=AssertionError('normal Docker dispatch touched')), \
             redirect_stdout(io.StringIO()) as result:
            self.assertEqual(actual.main(['--verify-operational-enrollment',scope]),0)
            prepare.assert_called_once_with(scope)
            self.assertFalse(json.loads(result.getvalue())['activation_authorized'])
        with patch.object(actual.os,'geteuid',return_value=1000), \
             patch.object(actual.os,'open',side_effect=AssertionError('protected path accessed')):
            with self.assertRaisesRegex(PermissionError,'PAPER_OWNER_ENROLLMENT_OWNER_REFUSED'):
                actual.prepare_operational_enrollment(scope)

if __name__=='__main__':unittest.main()
