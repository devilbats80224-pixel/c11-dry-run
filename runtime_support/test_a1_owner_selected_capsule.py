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
