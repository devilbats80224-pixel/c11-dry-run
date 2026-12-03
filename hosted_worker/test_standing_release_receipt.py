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

# A signed release alone doesn't prove the policy is still current. Each
# caller-supplied challenge must be answered by a distinct policy authority.
from standing_release_receipt import verify_current_release

policy_authority = Ed25519PrivateKey.generate()
policy_key = policy_authority.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
challenge = 'c' * 64
witness = dict(schema='C11_PAPER_CURRENT_POLICY_V1', state='active',
               policy_revision=bind['policy_revision'], policy_digest=bind['policy_digest'],
               receipt_sha256=sha256(good).hexdigest(), challenge=challenge,
               observed_ms=now-1, expires_ms=now+10_000)

def check_status(doc, *, signer=policy_authority, key=policy_key, requested=challenge, t=now):
    payload = raw(doc)
    return verify_current_release(good, sig, public, bind, requested, payload,
                                  signer.sign(payload), key, t)

assert check_status(witness), 'C11_SIGNED_FRESH_SEPARATE_POLICY_REQUIRED'
assert not check_status(dict(witness,state='revoked'))
assert not check_status(dict(witness,policy_revision=14))
assert not check_status(dict(witness,policy_digest='a'*64))
assert not check_status(dict(witness,receipt_sha256='a'*64))
assert not check_status(witness,requested='d'*64)
assert not check_status(witness,t=witness['expires_ms'])
assert not check_status(dict(witness,observed_ms=now+1))
assert not check_status(dict(witness,expires_ms=now+30_001))
assert not check_status(witness,signer=private,key=public)
assert not check_status(witness,signer=private)
assert not verify_current_release(good,sig,public,bind,challenge,None,None,policy_key,now)
print('C11_STANDING_RELEASE_REQUIRES_FRESH_INDEPENDENT_POLICY_CHALLENGE')
assert not check_status(dict(witness,observed_ms=case['issued_ms']-1,expires_ms=now+1))

# macOS Secure Enclave exposes a P-256 key and X9.62 DER signatures.
# Exercise the same wire format using ephemeral keys in Linux CI.
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

def native_key():
    k = ec.generate_private_key(ec.SECP256R1())
    return k, k.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)

mac_release, mac_release_pub = native_key()
mac_policy, mac_policy_pub = native_key()
mac_ticket = raw(dict(case,issuer=sha256(mac_release_pub).hexdigest()))
mac_ticket_sig = mac_release.sign(mac_ticket,ec.ECDSA(hashes.SHA256()))
mac_status = raw(dict(witness,receipt_sha256=sha256(mac_ticket).hexdigest()))
mac_status_sig = mac_policy.sign(mac_status,ec.ECDSA(hashes.SHA256()))
assert verify_current_release(mac_ticket,mac_ticket_sig,mac_release_pub,bind,challenge,
                              mac_status,mac_status_sig,mac_policy_pub,now), 'C11_MAC_HARDWARE_P256_WIRE_REQUIRED'
assert not verify_current_release(mac_ticket,mac_ticket_sig+b'\x00',mac_release_pub,bind,challenge,
                                  mac_status,mac_status_sig,mac_policy_pub,now)
assert not verify_current_release(mac_ticket,mac_ticket_sig,mac_release_pub,bind,challenge,
                                  mac_status,mac_status_sig,mac_release_pub,now)
assert not verify(mac_ticket,mac_ticket_sig,b'\x04'+bytes(64),bind,now)
print('C11_MAC_HARDWARE_P256_ROLE_AND_WIRE_FORMAT')
