"""Offline disposable Ed25519 fixtures. No real enrolled key or runtime wiring."""
from hashlib import sha256
from pathlib import Path
import sys
import unittest

SRC = Path(__file__).resolve().parent / 'source'
sys.path[:0] = [str(SRC/'c11_owned_modules'), str(SRC/'c11_worker')]
from binding import canonical
from fresh_epoch_receipt import POLICY_SCHEMA, PURPOSE, SCHEMA, verify_current_fresh_epoch
from standing_release_receipt import verify as verify_legacy


class CryptoReceipt(unittest.TestCase):
    def setUp(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except ImportError:
            self.skipTest('run in the existing offline Linux base with cryptography')
        self.r, self.p = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.rk, self.pk = self.r.public_key().public_bytes_raw(), self.p.public_key().public_bytes_raw()
        self.scope = dict(mode='FRESH_PAPER_EPOCH_V1', dry_run=True, wallet_usdt=1000,
            old_snapshot_receipt_sha='a'*64, new_volume_identity='b'*64,
            ledger_identity=[1,2], lock_identity=[1,3], archive_identity=[1,4],
            native_row_zero_proof_sha='c'*64, publication_binding='d'*64, generation_floor=8)
        self.expected = dict(scope=self.scope, candidate_runtime='e'*64,
             catalog_digest='f'*64, ci_evidence='1'*64, rollback_image='sha256:'+'2'*64,
             owner_nonce='3'*64, policy_digest='4'*64, policy_revision=7)
        self.ticket = {k:v for k,v in self.expected.items() if k!='scope'} | dict(
             schema=SCHEMA, operation=PURPOSE, issuer=sha256(self.rk).hexdigest(),
             scope_digest=sha256(canonical(self.scope)).hexdigest(), issued_ms=100, expires_ms=2000)
        self.challenge = '5'*64
        self.spent = set()
        self.calls = []

    def current(self, ticket=None, status=None, expected=None, challenge=None, *, now=500,
                release_signer=None, policy_signer=None):
        raw = canonical(self.ticket if ticket is None else ticket)
        ping = dict(schema=POLICY_SCHEMA, operation=PURPOSE, state='active',
              owner_nonce=self.ticket['owner_nonce'], ticket_sha256=sha256(raw).hexdigest(),
              challenge=self.challenge, observed_ms=300, expires_ms=600)
        ping = canonical(ping if status is None else ping | status)
        def unspent(n,d):
            self.calls.append((n,d))
            return n not in self.spent
        return verify_current_fresh_epoch(raw,(release_signer or self.r).sign(raw),self.rk,
            self.expected if expected is None else expected,
            self.challenge if challenge is None else challenge,
            ping,(policy_signer or self.p).sign(ping), self.pk,now,unspent)

    def test_dual_signature_fresh_purpose_and_durable_dependency(self):
        self.assertTrue(self.current())
        self.assertEqual(len(self.calls),1)
        self.spent.add(self.ticket['owner_nonce'])
        self.assertFalse(self.current())  # Replay denied only by fixture's consumed state.
        self.assertFalse(self.current(challenge='6'*64))

    def test_wrong_signed_purpose_and_legacy_route_substitutions(self):
        self.assertFalse(self.current(ticket=self.ticket | {'operation':'paper_only_cutover'}))
        self.assertFalse(self.current(status={'operation':'paper_only_cutover'}))
        # Even an authentic signature on this new ticket is never an ordinary
        # release approval; feed exact ordinary expected binding keys.
        from standing_release_receipt import BINDINGS
        exp={k:self.ticket.get(k,'7'*64) for k in BINDINGS}
        raw=canonical(self.ticket)
        self.assertFalse(verify_legacy(raw,self.r.sign(raw),self.rk,exp,500))
        self.assertEqual(self.calls,[])

    def test_tampered_trusted_scope_and_stale_proof_refused(self):
        for k,v in [('old_snapshot_receipt_sha','7'*64),('new_volume_identity','7'*64),
                    ('native_row_zero_proof_sha','7'*64),('ledger_identity',[1,7]),
                    ('archive_identity',[1,8]),('lock_identity',[1,9]),('publication_binding','7'*64),
                    ('generation_floor',9),('wallet_usdt',900),('dry_run',False)]:
            with self.subTest(k=k):
                self.assertFalse(self.current(expected=self.expected | {'scope':self.scope | {k:v}}))
        self.assertFalse(self.current(now=600))
        self.assertFalse(self.current(status={'ticket_sha256':'7'*64}))
        self.assertFalse(self.current(status={'state':'revoked'}))
        self.assertEqual(self.calls,[])

    def test_wrong_signature_and_wrong_owner_nonce_never_consult_nonce_state(self):
        self.assertFalse(self.current(release_signer=self.p))
        self.assertFalse(self.current(policy_signer=self.r))
        self.assertFalse(self.current(ticket=self.ticket | {'owner_nonce':'8'*64}))
        self.assertFalse(self.current(status={'owner_nonce':'8'*64}))
        self.assertEqual(self.calls,[])


if __name__ == '__main__':
    unittest.main()
