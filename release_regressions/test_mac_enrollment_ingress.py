"""Exact installer preflight and approval cannot be confused with launcher authority."""
import plistlib
import unittest
from hashlib import sha256

from launcher_policy_relay import expected_mac_policy_service_spec, frame
from mac_admin_registration import APP, PAYLOAD, PLIST, PROGRAM
from mac_enrollment_ingress import enroll_from_native_review
from mac_policy_boot import _BASE, _SIGNER
from test_mac_policy_boot import P256_PUBLIC_FIXTURE


class TestEnrollmentIngress(unittest.TestCase):
    def test_end_to_end_and_refusals(self):
        spec = expected_mac_policy_service_spec()
        spec.pop('BundleProgram')
        spec['Program'] = PROGRAM
        components = {PROGRAM:b'program', PAYLOAD:b'payload', PLIST:plistlib.dumps(spec)}
        def path(s):
            return tuple(s[1:].split('/'))
        files = {path(p):v for p,v in components.items()}
        files[_SIGNER] = b'current-signer'
        verifier = path(APP+'/Contents/MacOS/verify-pinned-signature')
        files[verifier] = b'actual-verifier'
        review = _BASE+('admin-review.json',)
        files[review] = frame(dict(schema='C11_MAC_ADMIN_INSTALLED_REVIEW_V1', **{
            k+'_sha256':sha256(components[p]).hexdigest()
            for k,p in [('program',PROGRAM),('payload',PAYLOAD),('plist',PLIST)]}))
        scope = dict(schema='PAPER_LAUNCH_POLICY_V1',state='active',policy_revision=1,
                     ledger_digest='d'*64,scope_digest='e'*64)
        deposits=[]
        prompts=[]
        def approve(doc):
            prompts.append(doc)
            return doc.copy()
        def read(p,_):
            if p not in files:
                raise FileNotFoundError
            return files[p]
        def run(**overrides):
            def commit(operations):
                deposits.append(tuple(o[0] for o in operations))
                return True
            return enroll_from_native_review(**(dict(read=read,current_scope=lambda:scope,
                current_roles=lambda:(P256_PUBLIC_FIXTURE,'a'*64),client_uid=501,
                authenticate_owner=approve,deposit=commit)|overrides))
        with self.assertRaises(ValueError):
            run(authenticate_owner=lambda _:None)
        with self.assertRaises(ValueError):
            run(authenticate_owner=lambda d:dict(d,scope_sha256='0'*64))
        def swapped(doc):
            files[verifier]=b'new verifier'
            return doc.copy()
        with self.assertRaises(ValueError):
            run(authenticate_owner=swapped)
        self.assertFalse(deposits)
        files[verifier]=b'actual-verifier'
        files[_BASE+('staged.json',)]=b'already staged'
        with self.assertRaises(PermissionError):
            run()
        self.assertFalse(prompts)
        self.assertFalse(deposits)
        del files[_BASE+('staged.json',)]
        self.assertEqual(run(),'C11_MAC_PUBLIC_ENROLLMENT_COMMITTED_NOT_AUTHORIZED_TO_LAUNCH')
        self.assertEqual(deposits,[('verify-pinned-signature','standing.json','enrollment.json')])
