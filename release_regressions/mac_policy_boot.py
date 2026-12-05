"""Assemble the Mac paper service from independently enrolled local capabilities.

The installer must supply the protected enrollment and existing signer. This
entry point owns neither private keys nor consent and never starts a worker.
"""
from hashlib import sha256
import json
import os
import re
import subprocess
import sys
import time

from launcher_policy_relay import (
    _assert_darwin_no_extended_acl, _make_native_signature_checker, _darwin_peer_ids,
    _mac_activated_policy_listener, _MAC_SOCKET_PATH,
    _read_protected_bytes, _read_protected_staged_release, connect_mac_policy, frame,
    serve_mac_protected_staged_release_once,
)

_BASE = ('private', 'var', 'db', 'paper-release')
_ENROLLMENT = _BASE + ('enrollment.json',)
_SIGNER = _BASE + ('bin', 'sign-current-policy')
_VERIFIER = _BASE + ('bin', 'verify-pinned-signature')
_FIELDS = {'schema', 'client_uid', 'release_pin', 'policy_pin',
           'verifier_sha256', 'signer_sha256'}
_DENIED = 'C11_MAC_PAPER_ENROLLMENT_REQUIRED'


# SEC 2 secp256r1 parameters. This is public-point input validation only;
# actual signatures are still verified by the enrolled native verifier.
_P256_PRIME = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
_P256_B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b


def _valid_p256_point(pin):
    x, y = int(pin[2:66], 16), int(pin[66:], 16)
    return (x < _P256_PRIME and y < _P256_PRIME
            and (y*y - (x*x*x - 3*x + _P256_B)) % _P256_PRIME == 0)


def parse_enrollment(raw):
    d = json.loads(raw)
    if (type(d) is not dict or set(d) != _FIELDS or frame(d) != raw
            or d['schema'] != 'C11_MAC_PAPER_ENROLLMENT_V1'
            or type(d['client_uid']) is not int or not 1 <= d['client_uid'] < 2**32-1):
        raise PermissionError(_DENIED)
    for k in ('verifier_sha256', 'signer_sha256'):
        if type(d[k]) is not str or not re.fullmatch('[0-9a-f]{64}', d[k]):
            raise PermissionError(_DENIED)
    # The release verifier accepts Ed25519 and P-256, but the native owner
    # policy signer is P-256 only. Do not admit an enrollment it cannot use.
    for k, pattern in (
        ('release_pin', r'([0-9a-f]{64}|04[0-9a-f]{128})'),
        ('policy_pin', r'04[0-9a-f]{128}'),
    ):
        if type(d[k]) is not str or not re.fullmatch(pattern, d[k]):
            raise PermissionError(_DENIED)
    if (d['release_pin'] == d['policy_pin'] or not _valid_p256_point(d['policy_pin'])
            or (len(d['release_pin']) == 130 and not _valid_p256_point(d['release_pin']))):
        raise PermissionError(_DENIED)
    return d


def read_enrollment(root_fd, parts, uid, check_acl):
    return parse_enrollment(_read_protected_bytes(root_fd, parts, uid, check_acl, limit=2048))


def read_boot_enrollment(root, acl):
    """Distinguish absent provisioning from rejected storage without leaking paths."""
    try:
        return read_enrollment(root, _ENROLLMENT, 0, acl)
    except FileNotFoundError:
        raise PermissionError('C11_MAC_PAPER_ENROLLMENT_MISSING') from None
    except (OSError, ValueError, TypeError, KeyError):
        raise PermissionError('C11_MAC_PAPER_ENROLLMENT_INVALID') from None


def checked_signer(sign, verify_signature, public_pin):
    def issue(document):
        signed = sign(document)
        if (type(signed) is not bytes or not 8 <= len(signed) <= 72
                or verify_signature(public_pin, signed, document) is not True):
            raise PermissionError('C11_MAC_PAPER_POLICY_SIGNER_MISMATCH')
        return signed
    return issue


_CAPABILITY_FAILURES = {
    'C11_MAC_PAPER_ENROLLMENT_MISSING', 'C11_MAC_PAPER_ENROLLMENT_INVALID',
    'C11_MAC_PAPER_SIGNER_UNAVAILABLE', 'C11_MAC_PAPER_SIGNER_MISMATCH',
    'C11_MAC_PAPER_VERIFIER_UNAVAILABLE', 'C11_MAC_PAPER_VERIFIER_MISMATCH',
    'C11_MAC_PAPER_STAGED_RELEASE_REQUIRED', 'C11_MAC_PAPER_CLIENT_UID_DENIED',
    'C11_MAC_POLICY_ENDPOINT_UNAVAILABLE', 'C11_MAC_POLICY_CONNECTION_RELEASE_DENIED',
    'C11_MAC_POLICY_CONNECTION_WITNESS_DENIED',
}


def verify_enrolled_capabilities(enrollment, read):
    """Refuse an incomplete installation before accepting any attachment."""
    for name, path in (('signer', _SIGNER), ('verifier', _VERIFIER)):
        label = 'C11_MAC_PAPER_' + name.upper()
        try:
            body = read(path, 4*1024*1024)
        except (OSError, KeyError, ValueError) as exc:
            raise PermissionError(label+'_UNAVAILABLE') from exc
        if type(body) is not bytes or not body or sha256(body).hexdigest()!=enrollment[name+'_sha256']:
            raise PermissionError(label+'_MISMATCH')


def safe_bootstrap_failure(exc):
    if type(exc) is PermissionError and str(exc) in _CAPABILITY_FAILURES:
        return str(exc)
    return _DENIED


def probe_installed_service():
    """Require an actual installed daemon proof before any Docker operation."""
    if sys.platform != 'darwin':
        raise PermissionError(_DENIED)
    root = os.open('/',os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
    acl = _assert_darwin_no_extended_acl
    try:
        d=read_boot_enrollment(root,acl)
        if os.geteuid()!=d['client_uid']:
            raise PermissionError('C11_MAC_PAPER_CLIENT_UID_DENIED')
        verify_enrolled_capabilities(d, lambda parts,limit:
            _read_protected_bytes(root,parts,0,acl,limit=limit))
        try:
            receipt,signature,expected=_read_protected_staged_release(root,_BASE+('staged.json',),0,acl)
        except (OSError,ValueError) as exc:
            raise PermissionError('C11_MAC_PAPER_STAGED_RELEASE_REQUIRED') from exc
    finally:
        os.close(root)
    from standing_release_receipt import verify_with_signature,verify_current_release_with_signature
    native=_make_native_signature_checker('/'+'/'.join(_VERIFIER))

    def ticket(*args):
        return verify_with_signature(*args,verify_signature=native)

    def witness(*args):
        return verify_current_release_with_signature(*args,verify_signature=native)

    decision,_=connect_mac_policy(receipt,signature,expected=expected,
        release_key=bytes.fromhex(d['release_pin']), policy_key=bytes.fromhex(d['policy_pin']),
        verify_ticket=ticket,verify_witness=witness,clock=lambda:time.time_ns()//1_000_000)
    return decision


def run_service():
    if sys.platform != 'darwin' or os.geteuid() != 0 or len(sys.argv) != 1:
        raise PermissionError(_DENIED)
    root = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        d = read_boot_enrollment(root, _assert_darwin_no_extended_acl)
        def read(parts, limit):
            return _read_protected_bytes(root, parts, 0, _assert_darwin_no_extended_acl,
                                         limit=limit)
        verify_enrolled_capabilities(d, read)
    finally:
        os.close(root)

    def sign(document):
        r = subprocess.run(['/' + '/'.join(_SIGNER), d['policy_pin']], input=document,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           env={'PATH': '/usr/bin:/bin'}, cwd='/', timeout=1, check=False)
        if r.returncode or not re.fullmatch(b'[0-9a-f]{16,144}\\n', r.stdout):
            raise PermissionError('C11_MAC_PAPER_POLICY_SIGNER_REFUSED')
        return bytes.fromhex(r.stdout[:-1].decode('ascii'))

    def stage(client):
        serve_mac_protected_staged_release_once(
            release_key=bytes.fromhex(d['release_pin']), allowed_uid=d['client_uid'],
            expected_verifier_sha256=d['verifier_sha256'], accepted_client=client,
            sign_policy=checked_signer(sign, _make_native_signature_checker('/'+'/'.join(_VERIFIER)),
                                       bytes.fromhex(d['policy_pin'])))

    def issue(raw):
        from mac_protected_issuer_entry import issue_from_installed_proof
        fd=os.open('/',os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            pin=_read_protected_bytes(fd,_BASE+('release-signer.sha256',),0,
                                    _assert_darwin_no_extended_acl,limit=65)
        finally:
            os.close(fd)
        if not re.fullmatch(rb'[0-9a-f]{64}\n',pin):
            raise PermissionError('C11_HOST_ISSUER_PIN_INVALID')
        return issue_from_installed_proof(raw,configured_release_signer_digest=pin[:-1].decode('ascii'))

    with _mac_activated_policy_listener() as listener:
        serve_installed_listener_once(listener,expected_address=_MAC_SOCKET_PATH,
            allowed_uid=d['client_uid'],peer_ids=_darwin_peer_ids,issue=issue,stage=stage)


def serve_installed_listener_once(listener, *, expected_address, allowed_uid, peer_ids, issue, stage):
    """Use the same launchd socket and owner identity; leave the old witness path intact."""
    import socket
    from mac_protected_issuer_entry import serve_issuance_request

    if (listener.family != socket.AF_UNIX
            or listener.getsockopt(socket.SOL_SOCKET,socket.SO_TYPE) != socket.SOCK_STREAM
            or os.path.realpath(listener.getsockname()) != os.path.realpath(expected_address)):
        raise PermissionError('C11_HOST_POLICY_LISTENER_MISMATCH')
    listener.settimeout(2)
    client,_=listener.accept()
    with client:
        if peer_ids(client)[0] != allowed_uid:
            raise PermissionError('C11_HOST_POLICY_PEER_DENIED')
        client.settimeout(2)
        lead=client.recv(1,socket.MSG_PEEK)
        if lead==b'{':
            stage(client)
        elif lead==b'c':
            serve_issuance_request(client,enrolled_uid=allowed_uid,peer_ids=peer_ids,issue=issue)
        else:
            raise ValueError('C11_HOST_POLICY_UNKNOWN_REQUEST')


if __name__ == '__main__':
    try:
        run_service()
    except (ValueError, PermissionError, OSError, subprocess.SubprocessError) as exc:
        sys.stderr.write(safe_bootstrap_failure(exc) + '\n')
        sys.exit(2)
