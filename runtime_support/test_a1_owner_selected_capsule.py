from hashlib import sha256
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from runtime_support.paper import a1_owner_selected_capsule as capsule
from runtime_support.paper.a1_owner_selected_capsule import _canonical, _check_capsule_payload


class CapsuleContent(unittest.TestCase):
    def test_exact_dual_receipt_scope_fields(self):
        p={k:sha256(k.encode()).hexdigest() for k in ('cid','image','prior_cid','old_image','backup_sha','bootproof_sha','network_id')}
        p|=dict(epoch='a'*32,role='candidate',control=[1,8],reservation=[1,9])
        row=p|dict(schema='C11_OPERATIONAL_SAME_ACCOUNT_SELECTED_V1',issued_ms=1000,expires_ms=2000)
        signed=_canonical(row)
        p['grant_sha']=sha256(signed).hexdigest()
        receipt=p|dict(schema='C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1')
        capsule=dict(grant=signed.hex(),boot=_canonical(receipt).hex(),signature='11',boot_signature='22')
        good=_canonical(capsule)
        _check_capsule_payload(good,p,1500)
        for k in ('cid','image','prior_cid','old_image','backup_sha','bootproof_sha','network_id'):
            with self.subTest(k=k),self.assertRaises(PermissionError):
                original=receipt|{k:'a'*64}
                _check_capsule_payload(_canonical(capsule|dict(boot=_canonical(original).hex())),p,1500)
        with self.assertRaises(PermissionError):
            _check_capsule_payload(good,p,2000)


    def test_rollback_pointer_retains_exact_previous_bytes_and_refuses_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            directory=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:
                new='c'*64;cid='d'*64
                prior=_canonical(dict(cid=cid,epoch='e'*32))
                previous=_canonical(dict(grant=prior.hex(),signature='11',boot='22',boot_signature='33'))
                old=sha256(prior).hexdigest()
                pointer=old.encode()+b"\n"
                (root/capsule.HOLD).write_bytes(pointer)
                (root/capsule.FILE.format(old)).write_bytes(previous)
                policy=dict(prior_cid=cid,epoch='e'*32,grant_sha=new,backup_sha='f'*64,
                            census_sha='a'*64,role='rollback')
                review=dict(schema='C11_OWNER_SELECTED_PRIOR_RETIRED_V1',epoch=policy['epoch'],
                            old_grant_sha=old,old_capsule_sha=sha256(previous).hexdigest(),
                            old_selected_cid=cid,new_grant_sha=new,new_backup_sha=policy['backup_sha'],
                            census_sha=policy['census_sha'],outcome='candidate-failed-held',consumed_sha='b'*64)
                def exact_write(fd,name,raw):
                    f=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o440,dir_fd=fd)
                    try:os.write(f,raw);os.fsync(f)
                    finally:os.close(f)
                def exact_read(fd,name,cap):
                    path=root/name
                    st=path.stat()
                    raw=path.read_bytes()
                    self.assertLessEqual(len(raw),cap)
                    return raw,(st.st_dev,st.st_ino,st.st_mtime_ns,st.st_ctime_ns)
                outcome=dict(schema='C11_OWNER_NATIVE_SELECTED_OUTCOME_V1',epoch=policy['epoch'],
                             cid=cid,grant_sha=old,consumed_sha='b'*64,outcome='candidate-failed-held')
                records={'verified-retired-selected-capsule.json':review,'verified-retired-selected-outcome.json':outcome}
                with patch.object(capsule,'_read_fixed_owner_record',side_effect=lambda fd,name:records[name]), \
                        patch.object(capsule,'_owner_pointer',side_effect=exact_read), \
                        patch.object(capsule,'_create_exact',side_effect=exact_write):
                    def inventory(state):return {1:{'containers':{cid:(state,())}}}
                    with self.assertRaises(PermissionError):
                        capsule._advance_verified_hold(directory,directory,policy,lambda:None,inventory('running'))
                    capsule._advance_verified_hold(directory,directory,policy,lambda:None,inventory('exited'))
                    self.assertEqual((root/capsule.HOLD).read_bytes(),new.encode()+b"\n")
                    self.assertEqual((root/f'operational-selected.{old}.retired-hold').read_bytes(),pointer)
                    self.assertEqual((root/capsule.FILE.format(old)).read_bytes(),previous)
                    with self.assertRaises(PermissionError):
                        capsule._advance_verified_hold(directory,directory,policy,lambda:None,inventory('exited'))
            finally:os.close(directory)

    def test_native_ack_rejects_stale_candidate_process_and_consumed_receipt(self):
        grant=dict(issued_ms=1000,expires_ms=2000,epoch='a'*32,cid='b'*64,runtime='c'*64,catalog='d'*64)
        pin='e'*64
        consumed=dict(schema='c11-compatible-six-consumed-v1',approval_sha=pin,
                      manifest_sha=grant['runtime'],catalog_sha=grant['catalog'],at_ms=1200)
        raw=_canonical(consumed)
        ack=dict(schema='C11_NATIVE_SELECTED_READY_V1',approval_sha=pin,consumed_sha=sha256(raw).hexdigest(),
                 epoch=grant['epoch'],cid=grant['cid'],runtime=grant['runtime'],start_ticks=456,at_ms=1300)
        status=dict(phase='NATIVE_RUN_ENTERED',code='OK',wall_ms=1250)
        capsule._check_ack(ack,raw,consumed,status,grant,pin,456)
        for newer_ack,newer_status,tick in (
                (ack,status,457),(ack|{'cid':'f'*64},status,456),(ack|{'consumed_sha':'f'*64},status,456),
                (ack,status|{'wall_ms':1100},456),(ack,status|{'phase':'REFUSED'},456)):
            with self.assertRaises(PermissionError):
                capsule._check_ack(newer_ack,raw,consumed,newer_status,grant,pin,tick)


    def test_live_kernel_shared_paper_policy_for_actual_worker(self):
        from runtime_support.paper.a1_fresh_install_bridge import verify_no_outbound_default
        names=('CapInh','CapPrm','CapEff','CapBnd','CapAmb')
        status='Uid: 1000 1000 1000 1000\nGid: 2000 2000 2000 2000\nNoNewPrivs: 1\n'+''.join(
            key+': 0000000000000000\n' for key in names)
        env=b'PATH=/usr/bin\x00HOSTNAME=selected-fixture\x00HOME=/home/worker\x00'
        args=dict(expected_env=['PATH=/usr/bin'],hostname='selected-fixture',home='/home/worker')
        capsule._verify_proc_fields(status,env,**args)
        for text,raw in ((status.replace('NoNewPrivs: 1','NoNewPrivs: 0'),env),
                         (status.replace('CapEff: 0000000000000000','CapEff: 0000000000000001'),env),
                         (status,env+b'UNEXPECTED_CREDENTIAL=synthetic\x00'),
                         (status,env.replace(b'/usr/bin',b'/foreign'))):
            with self.assertRaises(PermissionError):
                capsule._verify_proc_fields(text,raw,**args)
        header='Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n'
        v4='eth0 0100007F 00000000 0001 0 0 0 FFFFFFFF 0 0 0\n'
        v6='00000000000000000000000000000000 00 00000000000000000000000000000000 00 00000000000000000000000000000000 00000000 00000000 00000000 00000001 lo\n'
        verify_no_outbound_default(header+v4,v6)
        with self.assertRaises(ValueError):verify_no_outbound_default(header+v4.replace('0100007F','00000000'),v6)
        with self.assertRaises(ValueError):verify_no_outbound_default(header+v4,v6.replace(' lo',' eth0'))

    def test_start_display_is_not_authority_pid_and_only_absent_barrier_is_pending(self):
        cid='d'*64; image='sha256:'+'e'*64; calls=[]
        row=dict(Id=cid,Image=image,State=dict(Running=True,Status='running',Pid=71))
        def backend(arg):
            calls.append(arg)
            return cid[:12] if arg[0]=='start' else row
        self.assertEqual(capsule._start_exact_inspect(backend,lambda value,_:value,cid=cid,image=image,
                                                     check_daemon=lambda:None),71)
        self.assertEqual(calls,[('start',cid),('inspect','--type','container',cid)])
        with self.assertRaises(PermissionError):capsule._verify_started_instance(row,cid,image,expected_pid=72)
        with self.assertRaises(PermissionError):capsule._verify_started_instance(row|{'Id':'a'*64},cid,image)
        times=iter((1,2,3));result=iter((capsule.SelectedAckPending(),{'native':'ready'})); pauses=[]
        def read():
            x=next(result)
            if isinstance(x,Exception):raise x
            return x
        self.assertEqual(capsule._await_native_selected(read,3,clock=lambda:next(times),pause=pauses.append),{'native':'ready'})
        self.assertEqual(pauses,[.15])
        def invalid():raise FileNotFoundError('unrelated missing scope object')
        with self.assertRaises(FileNotFoundError):
            capsule._await_native_selected(invalid,3,clock=lambda:1,pause=pauses.append)
