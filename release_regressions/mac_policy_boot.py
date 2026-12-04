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

from launcher_policy_relay import (
    _assert_darwin_no_extended_acl, _make_native_signature_checker,
    _read_protected_bytes, frame, serve_mac_protected_staged_release_once,
)

_BASE = ('private', 'var', 'db', 'paper-release')
_ENROLLMENT = _BASE + ('enrollment.json',)
_SIGNER = _BASE + ('bin', 'sign-current-policy')
_VERIFIER = _BASE + ('bin', 'verify-pinned-signature')
_FIELDS = {'schema', 'client_uid', 'release_pin', 'policy_pin',
           'verifier_sha256', 'signer_sha256'}
_DENIED = 'C11_MAC_PAPER_ENROLLMENT_REQUIRED'


def parse_enrollment(raw):
    d = json.loads(raw)
    if (type(d) is not dict or set(d) != _FIELDS or frame(d) != raw
            or d['schema'] != 'C11_MAC_PAPER_ENROLLMENT_V1'
            or type(d['client_uid']) is not int or not 1 <= d['client_uid'] < 2**32-1):
        raise PermissionError(_DENIED)
    for k in ('verifier_sha256', 'signer_sha256'):
        if type(d[k]) is not str or not re.fullmatch('[0-9a-f]{64}', d[k]):
            raise PermissionError(_DENIED)
    for k in ('release_pin', 'policy_pin'):
        if type(d[k]) is not str or not re.fullmatch('([0-9a-f]{64}|04[0-9a-f]{128})', d[k]):
            raise PermissionError(_DENIED)
    if d['release_pin'] == d['policy_pin']:
        raise PermissionError(_DENIED)
    return d


def read_enrollment(root_fd, parts, uid, check_acl):
    return parse_enrollment(_read_protected_bytes(root_fd, parts, uid, check_acl, limit=2048))


def checked_signer(sign, verify_signature, public_pin):
    def issue(document):
        signed = sign(document)
        if (type(signed) is not bytes or not 8 <= len(signed) <= 72
                or verify_signature(public_pin, signed, document) is not True):
            raise PermissionError('C11_MAC_PAPER_POLICY_SIGNER_MISMATCH')
        return signed
    return issue


def run_service():
    if sys.platform != 'darwin' or os.geteuid() != 0 or len(sys.argv) != 1:
        raise PermissionError(_DENIED)
    root = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        d = read_enrollment(root, _ENROLLMENT, 0, _assert_darwin_no_extended_acl)
        signer = _read_protected_bytes(root, _SIGNER, 0, _assert_darwin_no_extended_acl,
                                       limit=4*1024*1024)
        if sha256(signer).hexdigest() != d['signer_sha256']:
            raise PermissionError(_DENIED)
    finally:
        os.close(root)

    def sign(document):
        r = subprocess.run(['/' + '/'.join(_SIGNER)], input=document,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           env={'PATH': '/usr/bin:/bin'}, cwd='/', timeout=1, check=False)
        if r.returncode or not re.fullmatch(b'[0-9a-f]{16,144}\\n', r.stdout):
            raise PermissionError('C11_MAC_PAPER_POLICY_SIGNER_REFUSED')
        return bytes.fromhex(r.stdout[:-1].decode('ascii'))

    # No fallback signer and no changes to macOS, credentials, Docker, or ledger.
    # The protected service verifies the same native binary against this enrollment.
    serve_mac_protected_staged_release_once(
        release_key=bytes.fromhex(d['release_pin']), allowed_uid=d['client_uid'],
        expected_verifier_sha256=d['verifier_sha256'],
        sign_policy=checked_signer(sign, _make_native_signature_checker('/'+'/'.join(_VERIFIER)),
                                   bytes.fromhex(d['policy_pin'])))


if __name__ == '__main__':
    try:
        run_service()
    except (ValueError, PermissionError, OSError, subprocess.SubprocessError):
        sys.stderr.write(_DENIED + '\n')
        sys.exit(2)
