"""Ordinary callers cannot supply evidence or make an installed signer run."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import unittest

from independent_release_review import digest
from launcher_policy_relay import frame
from mac_policy_boot import _BASE
from mac_protected_issuer_entry import issue_from_installed_proof, read_review_record


class ProtectedReviewEntry(unittest.TestCase):
    commit = 'a' * 40

    def setUp(self):
        sandbox = TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        root = Path(sandbox.name)
        self.state=root.joinpath(*_BASE)
        self.state.mkdir(parents=True)
        self.fd = os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        self.addCleanup(os.close,self.fd)
        self.path=self.state/'release-evidence.json'
        ci = {'merged': self.commit}
        self.row = dict(schema='C11_PROTECTED_RELEASE_EVIDENCE_V1', commit=self.commit,
                        ci_digest=digest(ci),expires_ms=200,
                        evidence=dict(ci=ci,finish_checks_ms=100))

    def read(self, commit=None, now=150):
        return read_review_record(self.fd,commit or self.commit,owner_uid=os.getuid(),
                                  check_acl=lambda _: None,clock_ms=lambda:now)

    def save(self):
        self.path.write_bytes(frame(self.row))
        self.path.chmod(0o444)

    def test_only_exact_unexpired_protected_evidence(self):
        self.save()
        self.assertEqual(self.read(), self.row)
        for expected, args in (('EVIDENCE_MISMATCH',{'commit':'b'*40}),
                               ('EVIDENCE_EXPIRED',{'now':200}),
                               ('EVIDENCE_EXPIRED',{'now':99})):
            with self.subTest(args=args), self.assertRaisesRegex(PermissionError,expected):
                self.read(**args)

    def test_no_worktree_substitution_or_tampered_digest(self):
        with self.assertRaisesRegex(PermissionError,'EVIDENCE_MISSING'):
            self.read()
        self.row['ci_digest']='b'*64
        self.save()
        with self.assertRaisesRegex(PermissionError,'EVIDENCE_MISMATCH'):
            self.read()
        self.path.chmod(0o666)
        with self.assertRaisesRegex(PermissionError,'STORAGE_UNTRUSTED'):
            self.read()

    def test_no_nonprivileged_installed_entry(self):
        with patch('sys.platform','darwin'),patch('os.geteuid',return_value=501):
            with self.assertRaisesRegex(PermissionError,'REQUIRES_INSTALLED_SERVICE'):
                issue_from_installed_proof(b'c11-paper-main-v1:'+b'a'*40,
                                           configured_release_signer_digest='0'*64)


class ProtectedReviewProducer(unittest.TestCase):
    def test_independent_verification_and_race(self):
        from copy import deepcopy
        from mac_protected_issuer_entry import prepare_protected_review
        from test_independent_release_review import BACKUP, CI, IMAGE, OLD, POLICY
        commit = CI['merged']
        policy=deepcopy(POLICY)
        facts=dict(ci=deepcopy(CI),backup=deepcopy(BACKUP),current=deepcopy(BACKUP),
                   rollback=OLD,parent=OLD,native_image=IMAGE,candidate_runtime='6'*64,
                   catalog_digest='7'*64,owner_policy_since_ms=10,finish_checks_ms=100)
        opts=dict(read_independent_evidence=lambda _: facts,read_policy=lambda: policy,
                  clock_ms=lambda: 200)
        ok='GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED'
        with self.assertRaisesRegex(ValueError,'PROVENANCE_MISSING'):
            prepare_protected_review(commit,verify_github_artifact=lambda _:True,**opts)
        result=prepare_protected_review(commit,verify_github_artifact=lambda _:ok,**opts)
        self.assertTrue(result.endswith(b'\n'))
        self.assertIn(commit.encode('ascii'),result)

        def changing(_):
            facts['current']['held_position_fingerprint']='0'*64
            return ok

        with self.assertRaisesRegex(PermissionError,'INDEPENDENT_EVIDENCE_REFUSED'):
            prepare_protected_review(commit,verify_github_artifact=changing,**opts)


class IssuerPeer(unittest.TestCase):
    def test_local_socket_rejects_foreign_peer_and_oversize_before_issue(self):
        from socket import SHUT_WR, socketpair
        from unittest.mock import Mock
        from mac_protected_issuer_entry import serve_issuance_request
        exact=b'c11-paper-main-v1:'+b'a'*40
        result=dict(state='C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED',staged_sha256='c'*64)
        for uid, request, error in ((502,exact,PermissionError), (501,exact+b'X',ValueError),
                                   (501,exact,None)):
            left,right=socketpair()
            with left,right,self.subTest(uid=uid,request=request):
                left.sendall(request)
                left.shutdown(SHUT_WR)
                issue=Mock(return_value=result)
                opts=dict(enrolled_uid=501,peer_ids=lambda _:(uid,20),issue=issue)
                if error:
                    with self.assertRaises(error):
                        serve_issuance_request(right,**opts)
                    issue.assert_not_called()
                else:
                    serve_issuance_request(right,**opts)
                    issue.assert_called_once_with(exact)
                    self.assertEqual(left.recv(256),frame(result))


class SharedMacListener(unittest.TestCase):
    def test_one_existing_listener_routes_both_protocols_without_reenrollment(self):
        import socket
        from unittest.mock import Mock
        from mac_policy_boot import serve_installed_listener_once
        exact=b'c11-paper-main-v1:'+b'a'*40
        result=dict(state='C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED',staged_sha256='c'*64)
        with TemporaryDirectory(prefix='c11-sock-',dir='/tmp') as tmp:
            path=str(Path(tmp)/'test.sock')
            address=path
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(path)
                listener.listen()
                issue=Mock(return_value=result)
                stage=Mock(side_effect=lambda c: c.sendall(c.recv(16)))
                for uid,request,expected in ((501,exact,frame(result)),
                                             (501,b'{}\n',b'{}\n'),(502,exact,None)):
                    with socket.socket(socket.AF_UNIX) as c:
                        c.settimeout(2)
                        c.connect(path)
                        c.sendall(request)
                        c.shutdown(socket.SHUT_WR)
                        args=dict(expected_address=address,allowed_uid=501,
                                  peer_ids=lambda _:(uid,20),issue=issue,stage=stage)
                        if expected is None:
                            with self.assertRaisesRegex(PermissionError,'PEER_DENIED'):
                                serve_installed_listener_once(listener,**args)
                        else:
                            serve_installed_listener_once(listener,**args)
                            self.assertEqual(c.recv(256),expected)
                issue.assert_called_once_with(exact)
                stage.assert_called_once()


class ExistingStageRetirement(unittest.TestCase):
    def test_only_expired_enrolled_signature_may_retire(self):
        from mac_protected_issuer_entry import signed_stage_has_expired
        old=frame(dict(schema='C11_MAC_STAGED_RELEASE_V1',
            ticket=b'{"expires_ms":200}'.hex(), signature=b'signature'.hex(),expected={'fix':1}))
        def verify(body, signature, key, expected, at):
            return (body==b'{"expires_ms":200}' and signature==b'signature' and key==b'pinned'
                    and expected=={'fix':1} and at==199)
        assert signed_stage_has_expired(old,release_key=b'pinned',verify_ticket=verify,now_ms=200)
        assert not signed_stage_has_expired(old,release_key=b'pinned',verify_ticket=verify,now_ms=199)
        assert not signed_stage_has_expired(old,release_key=b'foreign',verify_ticket=verify,now_ms=201)
        assert not signed_stage_has_expired(old.replace(b'signature',b'corrupted',1),
            release_key=b'pinned',verify_ticket=verify,now_ms=201)


class OwnerIssuanceClient(unittest.TestCase):
    def test_only_native_peer_and_unambiguous_result(self):
        from socket import SHUT_WR, socketpair
        from mac_protected_issuer_entry import _request_issuance
        result=dict(state='C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED',staged_sha256='c'*64)
        for uid, response, error in ((501,frame(result),PermissionError),
                                      (0,b'',PermissionError),(0,frame(result)+b'{}\n',ValueError),
                                      (0,frame(result),None)):
            left,right=socketpair()
            with left,right,self.subTest(uid=uid,response=response):
                right.sendall(response)
                right.shutdown(SHUT_WR)
                if error is not None:
                    with self.assertRaises(error):
                        _request_issuance(left,'a'*40,peer_ids=lambda _:(uid,0))
                else:
                    self.assertEqual(_request_issuance(left,'a'*40,peer_ids=lambda _:(uid,0)),result)
                    self.assertEqual(right.recv(128),b'c11-paper-main-v1:'+b'a'*40)
