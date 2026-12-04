"""Use real CryptoKit through the host bridge on a fixture-only receipt."""
import json
import os
import socket
import sys
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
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

from launcher_policy_relay import prepare_verified_staged_release, _read_protected_staged_release  # noqa: E402
from tempfile import TemporaryDirectory

packet = prepare_verified_staged_release(valid, sig, expected=binding, release_key=pin,
                                         now_ms=12, verify_ticket=verify)
with TemporaryDirectory() as scratch:
    root = Path(scratch)
    record = root / 'staged.json'
    record.write_bytes(packet)
    record.chmod(0o600)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        assert _read_protected_staged_release(fd, ('staged.json',), os.getuid()) == (valid, sig, binding)
    finally:
        os.close(fd)

for raw, proof, expected, trusted_pin, now in (
    (valid, sig, binding, pin, 20),
    (valid, sig, dict(binding, scope_digest='c'*64), pin, 12),
    (valid, sig, binding, bytes(32), 12),
    (valid, b'0'*64, binding, pin, 12),
    (live, sign(live), binding, pin, 12),
):
    try:
        prepare_verified_staged_release(raw, proof, expected=expected, release_key=trusted_pin,
                                        now_ms=now, verify_ticket=verify)
    except PermissionError as exc:
        assert str(exc) == 'C11_HOST_POLICY_RELEASE_NOT_VERIFIED'
    else:
        raise AssertionError('invalid staged release was prepared')
print('C11_MAC_VERIFIED_STAGE_ROUNDTRIP_PASS')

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

from launcher_policy_relay import bind_verified_policy_responder, frame, serve_policy_connection  # noqa: E402

policy_key = bytes.fromhex(check_output([signer, 'policy', 'pin']).decode().strip())
assert policy_key != pin
owner_policy = dict(schema='PAPER_LAUNCH_POLICY_V1', state='active',
                    **{k: binding[k] for k in ('policy_revision', 'ledger_digest', 'scope_digest')})
bindings = dict(binding, policy_digest=sha256(frame(owner_policy)).hexdigest())
policy_snapshot = frame(owner_policy)
def sign_policy(statement):
    return bytes.fromhex(check_output([signer, 'policy'], input=statement).decode().strip())
verify_policy = checked_signer(sign_policy, check_signature, policy_key)

releases = []
for digit in ('1', '2'):
    expected = dict(bindings, candidate_base_image='sha256:'+digit*64, candidate_runtime=digit*64)
    ticket = pack(dict(claims, **expected))
    digest = sha256(ticket).hexdigest()
    responder = bind_verified_policy_responder(ticket, sign(ticket), expected=expected,
        release_key=pin, read_policy=lambda: owner_policy.copy(), verify_ticket=verify,
        sign_policy=verify_policy, now_ms=lambda: 12)
    releases.append((digest, responder, ticket, sign(ticket), expected))

def request(digest, challenge, stage, expect_success):
    server, client = socket.socketpair()
    with server, client, ThreadPoolExecutor(max_workers=1) as pool:
        client.settimeout(2)
        accepted, issue, ticket, ticket_sig, expected = stage
        fut = pool.submit(serve_policy_connection, server, allowed_uid=os.getuid(),
                          verified_receipt=lambda requested: requested == accepted, issue=issue)
        client.sendall(frame({'schema':'C11_POLICY_PROBE_V1','receipt_sha256':digest,'challenge':challenge}))
        if not expect_success:
            try:
                fut.result(timeout=2)
            except PermissionError:
                return
            raise AssertionError('expected release or policy mismatch to be denied')
        with client.makefile('rb') as stream:
            response = json.loads(stream.readline(9000))
        fut.result(timeout=2)
        assert response['schema'] == 'C11_POLICY_REPLY_V1'
        status = bytes.fromhex(response['status'])
        from standing_release_receipt import verify_current_release_with_signature
        assert check_signature(policy_key, bytes.fromhex(response['signature']), status)
        assert verify_current_release_with_signature(ticket, ticket_sig, pin, expected,
            challenge, status, bytes.fromhex(response['signature']), policy_key,
            12, verify_signature=check_signature), 'C11_MAC_POLICY_SIGNED_WITNESS_REJECTED_BY_WORKER'
        payload = json.loads(status)
        assert payload['receipt_sha256'] == digest and payload['challenge'] == challenge

request(releases[0][0], 'a'*64, releases[0], True)
request(releases[0][0], 'b'*64, releases[1], False)
request(releases[1][0], 'b'*64, releases[1], True)
assert frame(owner_policy) == policy_snapshot
owner_policy['state'] = 'revoked'
request(releases[1][0], 'c'*64, releases[1], False)
print('C11_MAC_SAME_POLICY_ACCEPTS_TWO_FIXTURE_RELEASES_WITHOUT_REENROLLMENT')
