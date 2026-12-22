from hashlib import sha256
import unittest
from runtime_support.paper.a1_owner_selected_capsule import _canonical, _check_capsule_payload


class CapsuleContent(unittest.TestCase):
    def test_exact_dual_receipt_scope_fields(self):
        p={k:sha256(k.encode()).hexdigest() for k in ('cid','image','prior_cid','old_image','backup_sha','bootproof_sha')}
        p|=dict(epoch='a'*32,role='candidate',control=[1,8],reservation=[1,9])
        row=p|dict(schema='C11_OPERATIONAL_SAME_ACCOUNT_SELECTED_V1',issued_ms=1000,expires_ms=2000)
        signed=_canonical(row)
        p['grant_sha']=sha256(signed).hexdigest()
        receipt=p|dict(schema='C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1')
        capsule=dict(grant=signed.hex(),boot=_canonical(receipt).hex(),signature='11',boot_signature='22')
        good=_canonical(capsule)
        _check_capsule_payload(good,p,1500)
        for k in ('cid','image','prior_cid','old_image','backup_sha','bootproof_sha'):
            with self.subTest(k=k),self.assertRaises(PermissionError):
                original=receipt|{k:'a'*64}
                _check_capsule_payload(_canonical(capsule|dict(boot=_canonical(original).hex())),p,1500)
        with self.assertRaises(PermissionError):
            _check_capsule_payload(good,p,2000)
