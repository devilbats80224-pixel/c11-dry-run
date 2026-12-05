"""Only an independently authorized stable release may reach the protected publisher."""
from copy import deepcopy
import json
import unittest

from mac_release_issuance import issue_standing_release
from test_independent_release_review import BACKUP, CI, IMAGE, OLD, POLICY

RELEASE='046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c2964fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5'
POLICY_KEY='047cf27b188d034f7e8a52380304b51ac3c08969e277f21b35a60b48fc4766997807775510db8ed040293d9ac69f7430dbba7dade63ce982299e04b79d227873d1'


class Issuer(unittest.TestCase):
    def setUp(self):
        self.policy=POLICY.copy()
        self.evidence=dict(ci=deepcopy(CI),backup=deepcopy(BACKUP),current=deepcopy(BACKUP),
            rollback=OLD,parent=OLD,native_image=IMAGE,candidate_runtime='6'*64,
            catalog_digest='7'*64,owner_policy_since_ms=10,finish_checks_ms=100)
        self.published=[]
        self.issued=[]

    def sign(self, packet):
        self.issued.append(json.loads(packet))
        return b'signature-fixture'

    def publish(self, body, recheck):
        if recheck() is not True:
            return False
        self.published.append(json.loads(body))
        return True

    def issue(self, **override):
        opts=dict(read_evidence=lambda:self.evidence,read_policy=lambda:self.policy,
            read_enrollment=lambda:{'release_pin':RELEASE,'policy_pin':POLICY_KEY},
            verify_artifact=lambda _:'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED',
            verify_ticket=lambda _t,s,k,_e,_n:s==b'signature-fixture' and k==bytes.fromhex(RELEASE),
            independent_signer=self.sign,publish_once=self.publish,clock_ms=lambda:200,nonce='0'*64)
        return issue_standing_release(**(opts|override))

    def test_two_versions_same_registered_policy(self):
        self.assertEqual(self.issue()['state'],'C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED')
        self.evidence['candidate_runtime']='8'*64
        self.issue(nonce='1'*64)
        self.assertEqual(len(self.published),2)
        self.assertEqual(self.published[0]['expected']['ledger_digest'],self.published[1]['expected']['ledger_digest'])
        self.assertNotEqual(self.published[0]['ticket'],self.published[1]['ticket'])

    def test_refuses_unverified_artifact_before_signing(self):
        with self.assertRaises(ValueError):
            self.issue(verify_artifact=lambda _:True)
        self.assertEqual((self.issued,self.published),([],[]))

    def test_refuses_mutation_after_independent_signing(self):
        def sign(packet):
            self.policy['state']='revoked'
            return self.sign(packet)
        with self.assertRaises(ValueError):
            self.issue(independent_signer=sign)
        self.assertEqual(len(self.issued),1)
        self.assertEqual(self.published,[])

    def test_invalid_signature_and_refused_publisher(self):
        for opts, error in (({'verify_ticket':lambda *_:False},PermissionError),
                            ({'publish_once':lambda *_:False},ValueError)):
            with self.subTest(opts=opts), self.assertRaises(error):
                self.issue(**opts)
        self.assertEqual(self.published,[])


    def test_request_can_select_only_an_independently_verified_commit(self):
        from mac_release_issuance import issue_requested_release
        asked = []
        transaction_calls = []

        def read(commit):
            asked.append(commit)
            return self.evidence

        def transaction(operation):
            transaction_calls.append(True)
            return operation(self.sign, self.publish)

        opts = dict(read_protected_evidence=read, transaction=transaction,
            read_policy=lambda: self.policy,
            read_enrollment=lambda: {'release_pin': RELEASE, 'policy_pin': POLICY_KEY},
            verify_artifact=lambda _: 'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED',
            verify_ticket=lambda *_: True, clock_ms=lambda: 200)
        exact = b'c11-paper-main-v1:' + b'a' * 40
        self.evidence['ci']['merged'] = 'a' * 40
        for bad in (exact+b'\n', exact+b' --trusted', exact.replace(b'a'*40,b'A'*40),
                    b'{"policy":"active","commit":"' + b'a'*40 + b'"}'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'REQUEST_INVALID'):
                issue_requested_release(bad, **opts)
        self.assertEqual((asked, transaction_calls), ([], []))
        with self.assertRaisesRegex(ValueError, 'REQUESTED_COMMIT_MISMATCH'):
            issue_requested_release(exact.replace(b'a'*40, b'b'*40), **opts)
        self.assertEqual(self.issued, [])
        self.assertEqual(issue_requested_release(exact, **opts)['state'],
                         'C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED')
        self.assertEqual(set(asked), {'a'*40, 'b'*40})
        self.assertEqual(len(self.issued), 1)


class ProtectedFileTransaction(unittest.TestCase):
    def test_two_automatic_rotations_require_verifiable_retirement(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import os
        from mac_release_issuance import protected_issuance_transaction
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            fd=os.open(tmp,os.O_RDONLY|os.O_DIRECTORY)
            def run(marker, retire=None):
                def native():
                    self.assertEqual((root/'issuance-review.json').read_bytes(),b'review:'+marker)
                    return b'native-signature'
                def operation(sign,publish):
                    self.assertEqual(sign(b'review:'+marker),b'native-signature')
                    self.assertTrue(publish(b'staged:'+marker,lambda:True))
                protected_issuance_transaction(fd,owner_uid=os.getuid(),check_directory_acl=lambda _:None,
                    operation=operation,sign_installed=native,retire_previous=retire)
            try:
                run(b'first')
                with self.assertRaisesRegex(PermissionError,'PRIOR_STAGED_RELEASE_NOT_RETIRED'):
                    run(b'second')
                run(b'second',lambda data:data==b'staged:first')
                self.assertEqual((root/'staged.json').read_bytes(),b'staged:second')
                self.assertFalse((root/'issuance-review.json').exists())
            finally:
                os.close(fd)


class InstalledMacEntry(unittest.TestCase):
    def test_no_authorized_service_no_operation(self):
        from unittest.mock import Mock, patch
        from mac_release_issuance import installed_native_transaction
        operation=Mock()
        with patch('sys.platform','darwin'),patch('os.geteuid',return_value=501):
            with self.assertRaisesRegex(PermissionError,'REQUIRES_AUTHORIZED_SERVICE'):
                installed_native_transaction(operation=operation,approved_release_signer_sha256='0'*64)
        operation.assert_not_called()
