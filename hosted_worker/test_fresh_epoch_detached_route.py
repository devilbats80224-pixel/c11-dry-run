"""Actual detached parent routing must never fall back to resume."""
from pathlib import Path
import sys
from unittest import TestCase, mock
sys.path[:0] = [str(Path(__file__).resolve().parent / 'source/c11_owned_modules'),
                str(Path(__file__).resolve().parent / 'source/c11_worker')]
from binding import Hold
import release_stage

class FreshDetachedRoute(TestCase):
    def test_fresh_envelope_never_enters_resume_or_default(self):
        fresh = {'schema': 'C11_DOCKER_FRESH_REVIEW_V1'}
        with mock.patch.object(release_stage, '_review_detached_fresh', side_effect=Hold('fresh review')) as check, \
             mock.patch.object(release_stage, '_paper_envelope_scope', side_effect=AssertionError('resume called')):
            with self.assertRaisesRegex(Hold, 'fresh review'):
                release_stage._run_docker_paper_envelope(fresh, detached=True)
            check.assert_called_once_with(fresh)

    def test_inline_mount_cannot_select_fresh_envelope(self):
        fresh = {'schema': 'C11_DOCKER_FRESH_REVIEW_V1'}
        with mock.patch.object(release_stage, '_review_detached_fresh') as check:
            with self.assertRaisesRegex(PermissionError, 'C11_FRESH_DETACHED_MOUNT_REQUIRED'):
                release_stage._run_docker_paper_envelope(fresh, detached=False)
            check.assert_not_called()

    def test_exact_new_route_refuses_without_independent_installed_trust(self):
        fresh = dict(schema='C11_DOCKER_FRESH_REVIEW_V1', expected={},ticket='00',
                     signature='00',old_backup_receipt={},publication_mount=[])
        with mock.patch('stage_pin.FRESH_TRUST_SHA', None, create=True), \
             mock.patch.object(release_stage, '_read_standing_record', side_effect=AssertionError('untrusted reads')):
            with self.assertRaisesRegex(Hold, 'C11_FRESH_DETACHED_TRUST_NOT_ENROLLED'):
                release_stage._run_docker_paper_envelope(fresh, detached=True)

    def test_protected_wire_accepts_only_same_fresh_challenge_and_policy(self):
        from hashlib import sha256
        import json, os, threading
        from binding import canonical
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from fresh_epoch_receipt import POLICY_SCHEMA, PURPOSE
        key=Ed25519PrivateKey.generate()
        pin=key.public_key().public_bytes_raw()
        ticket=b'disposable signed ticket test identity'
        d=dict(owner_nonce='a'*64,issued_ms=1000,expires_ms=2000)
        for mutation in ({}, {'operation':'paper_only_cutover'}, {'challenge':'f'*64}):
            ask, send=os.pipe()
            recv, answer=os.pipe()
            def broker():
                try:
                    request=json.loads(os.read(ask,512))
                    proof=canonical(dict(schema=POLICY_SCHEMA,operation=PURPOSE,state='active',
                        owner_nonce=d['owner_nonce'],ticket_sha256=sha256(ticket).hexdigest(),
                        challenge=request['challenge'],observed_ms=1100,expires_ms=1300) | mutation)
                    os.write(answer,canonical(dict(schema='C11_POLICY_REPLY_V1',status=proof.hex(),
                                                    signature=key.sign(proof).hex()))+b'\n')
                finally:
                    os.close(ask)
                    os.close(answer)
            peer=threading.Thread(target=broker)
            peer.start()
            try:
                with mock.patch.object(release_stage, '_fresh_policy_wire_fds', return_value=(recv, send)):
                    if mutation:
                        with self.assertRaisesRegex(Hold,'C11_FRESH_DETACHED_POLICY_REFUSED'):
                            release_stage._probe_detached_fresh_policy(ticket,d,pin,lambda:1200)
                    else:
                        release_stage._probe_detached_fresh_policy(ticket,d,pin,lambda:1200)
            finally:
                os.close(recv)
                os.close(send)
                peer.join(3)
