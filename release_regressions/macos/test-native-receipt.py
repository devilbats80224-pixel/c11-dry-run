"""Use real CryptoKit through the host bridge on a fixture-only receipt."""
import json
import sys
from hashlib import sha256
from pathlib import Path
from subprocess import check_output

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root / 'release_regressions'),
                str(root / 'hosted_worker/source/c11_owned_modules'),
                str(root / 'hosted_worker/source/c11_worker')]
from launcher_policy_relay import _make_native_signature_checker, _make_native_ticket_verifier  # noqa: E402
from mac_policy_boot import checked_signer  # noqa: E402

path, signer = sys.argv[1:]
pin = bytes.fromhex(check_output([signer, 'pin']).decode().strip())
binding = dict(policy_revision=1, **{
    k: 'a' * 64 for k in ('policy_digest', 'ledger_digest', 'scope_digest',
                          'candidate_runtime', 'catalog_digest', 'ci_evidence', 'backup_evidence')
}, **{k: 'sha256:' + 'b' * 64 for k in ('parent_image', 'rollback_image', 'candidate_base_image')})
claims = dict(binding, issuer=sha256(pin).hexdigest(), operation='paper_only_cutover',
              schema='C11_PAPER_STANDING_RELEASE_V1', issued_ms=11, expires_ms=20,
              owner_policy_since_ms=2, finish_checks_ms=10, nonce='c' * 64)
def pack(doc):
    return json.dumps(doc, sort_keys=True, separators=(',', ':')).encode('ascii')
def sign(raw):
    return bytes.fromhex(check_output([signer], input=raw).decode().strip())

verify = _make_native_ticket_verifier(path)
valid = pack(claims)
sig = sign(valid)
assert verify(valid, sig, pin, binding, 12), 'signed exact paper receipt'
assert not verify(valid, sig, pin, binding, 20), 'expired receipt'
assert not verify(valid, sig, pin, dict(binding, scope_digest='c'*64), 12), 'wrong scope'
assert not verify(valid, sig, bytes(32), binding, 12), 'wrong pin'
assert not verify(valid, b'\x00'*64, pin, binding, 12), 'invalid signature'
live = pack(dict(claims, operation='live_trade'))
assert not verify(live, sign(live), pin, binding, 12), 'even signed live operation is denied'
assert not _make_native_ticket_verifier(path + '.absent')(valid, sig, pin, binding, 12)
print('C11_MAC_HOST_NATIVE_PAPER_RECEIPT_CHAIN_PASS')

check_signature = _make_native_signature_checker(path)
status = pack({'schema': 'C11_PAPER_CURRENT_POLICY_V1', 'state': 'active'})
assert check_signature(pin, checked_signer(sign, check_signature, pin)(status), status)
try:
    checked_signer(sign, check_signature, bytes(32))(status)
except PermissionError as exc:
    assert str(exc) == 'C11_MAC_PAPER_POLICY_SIGNER_MISMATCH'
else:
    raise AssertionError('a witness from the wrong enrolled policy signer was accepted')
print('C11_MAC_POLICY_BOOTSTRAP_NATIVE_SIGNER_PROOF_PASS')
