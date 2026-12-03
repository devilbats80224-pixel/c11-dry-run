"""Synthetic issuance proves timing and binding only; no production credential."""
import json
from hashlib import sha256
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from standing_release_receipt import verify

def raw(d):
    return json.dumps(d, sort_keys=True, separators=(',', ':')).encode('ascii')

policy_at = 1_000_000
ready_at = policy_at + 80 * 60_000
now = ready_at + 15_000
private = Ed25519PrivateKey.generate()
public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
bind = dict(policy_revision=13, policy_digest='1'*64, ledger_digest='2'*64,
            scope_digest='3'*64, candidate_runtime='4'*64, catalog_digest='5'*64,
            ci_evidence='6'*64, backup_evidence='7'*64, parent_image='sha256:'+'8'*64,
            rollback_image='sha256:'+'9'*64, candidate_base_image='sha256:'+'a'*64)
case = dict(bind, schema='C11_PAPER_STANDING_RELEASE_V1', operation='paper_only_cutover',
            issuer=sha256(public).hexdigest(), issued_ms=ready_at, expires_ms=ready_at+120_000,
            owner_policy_since_ms=policy_at, finish_checks_ms=ready_at, nonce='f'*64)
good = raw(case)
sig = private.sign(good)

def assert_reject(p, sig_data=None, t=now, key=public, expected=bind):
    data = raw(p)
    assert not verify(data, sig_data if sig_data is not None else private.sign(data), key, expected, t)

assert verify(good, sig, public, bind, now), 'C11_AUTH_RECEIPT_AFTER_DELAY_EXPECTED_ACCEPT'
assert_reject(dict(case, ledger_digest='0'*64))
assert_reject(dict(case, operation='live_trade'))
assert_reject(dict(case, nonce='e'*64), sig)
assert_reject(dict(case, finish_checks_ms=ready_at+1))
assert_reject(dict(case, expires_ms=ready_at+900_001))
assert_reject(case, t=case['expires_ms'])
assert_reject(case, key=Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
assert_reject(case, expected=dict(bind,policy_revision=14))
assert not verify(good, sig, None, bind, now)
print('C11_STANDING_RECEIPT_SIGNED_EXACT_PAPER_SCOPE_AFTER_CI')
