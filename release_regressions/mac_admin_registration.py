"""Register an independently enrolled C11 system job; never install or start a Worker."""

import json
import os
import plistlib
import subprocess
import sys
import time
from hashlib import sha256

from launcher_policy_relay import (
    _assert_darwin_no_extended_acl, _make_native_signature_checker,
    _read_protected_bytes, _read_protected_policy, _read_protected_staged_release,
    expected_mac_policy_service_spec, frame,
)

LABEL = 'org.pokadot.paper-release'
APP = '/Library/Application Support/Pokadot/PaperRelease.app'
PROGRAM = APP + '/Contents/MacOS/paper-release-policy'
PLIST = '/Library/LaunchDaemons/' + LABEL + '.plist'
_DENIED = 'C11_MAC_ADMIN_TRUST_NOT_READY'


def qualify_registration(spec, policy, expected, *, signature_verified):
    exact = expected_mac_policy_service_spec()
    exact.pop('BundleProgram')
    exact['Program'] = PROGRAM
    if (signature_verified is not True or type(spec) is not dict or spec != exact
            or spec['RunAtLoad'] is not False or type(policy) is not dict
            or policy.get('schema') != 'PAPER_LAUNCH_POLICY_V1'
            or policy.get('state') != 'active' or type(expected) is not dict):
        return False
    fields = ('policy_revision', 'ledger_digest', 'scope_digest')
    return (all(k in policy and policy[k] == expected.get(k) for k in fields)
            and sha256(frame(policy)).hexdigest() == expected.get('policy_digest'))


def register_checked(*, qualify, query, bootstrap):
    if qualify() is not True:
        raise PermissionError(_DENIED)
    if query() is True:
        return 'C11_MAC_FIXED_ENTRY_ALREADY_REGISTERED_NOT_DRY_RUN'
    bootstrap(PLIST)
    if query() is not True:
        raise PermissionError('C11_MAC_ADMIN_REGISTRATION_NOT_OBSERVED')
    return 'C11_MAC_FIXED_ENTRY_REGISTERED_NOT_DRY_RUN'


def qualify_installed():
    from mac_policy_boot import _BASE, _ENROLLMENT, _VERIFIER, read_enrollment, verify_enrolled_capabilities
    from standing_release_receipt import verify_with_signature

    acl = _assert_darwin_no_extended_acl
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        def read(parts, limit):
            return _read_protected_bytes(fd, parts, 0, acl, limit=limit)
        # Independent administrator deposit: this code cannot create or replace
        # the reviewed hash record and accepts no command-line trust pin.
        review = read(_BASE + ('admin-review.json',), 1024)
        pins = json.loads(review)
        if (type(pins) is not dict or frame(pins) != review
                or set(pins) != {'schema', 'program_sha256', 'payload_sha256', 'plist_sha256'}
                or pins['schema'] != 'C11_MAC_ADMIN_INSTALLED_REVIEW_V1'):
            return False
        for label, path, limit in (
                ('program', PROGRAM, 4*1024*1024), ('plist', PLIST, 8192),
                ('payload', APP + '/Contents/Resources/paper-policy.pyz', 262144)):
            body = read(tuple(path[1:].split('/')), limit)
            if sha256(body).hexdigest() != pins[label + '_sha256']:
                return False
            if label == 'plist':
                spec = plistlib.loads(body)
        enrollment = read_enrollment(fd, _ENROLLMENT, 0, acl)
        verify_enrolled_capabilities(enrollment, read)
        policy = _read_protected_policy(fd, _BASE+('standing.json',), 0, acl)
        data, sig, expected = _read_protected_staged_release(fd, _BASE+('staged.json',), 0, acl)
        verify = _make_native_signature_checker('/'+'/'.join(_VERIFIER))
        trust = verify_with_signature(data, sig, bytes.fromhex(enrollment['release_pin']), expected,
                                      time.time_ns()//1_000_000, verify_signature=verify)
        return qualify_registration(spec, policy, expected, signature_verified=trust)
    finally:
        os.close(fd)


def is_exact_registered_job(output):
    lines = [line.strip() for line in output.splitlines()]
    return (f'path = {PLIST}' in lines and f'program = {PROGRAM}' in lines)


def register_installed():
    if sys.platform != 'darwin' or os.geteuid() != 0:
        raise PermissionError(_DENIED)

    def launch(*args):
        return subprocess.run(['/bin/launchctl', *args], check=False,
                              stdout=subprocess.PIPE, text=True, stderr=subprocess.DEVNULL,
                              cwd='/', env={'PATH':'/usr/bin:/bin'}, timeout=10)

    def readback():
        result = launch('print', 'system/'+LABEL)
        if result.returncode:
            return False
        if not is_exact_registered_job(result.stdout):
            raise PermissionError('C11_MAC_ADMIN_REGISTRATION_NOT_OBSERVED')
        return True

    def bootstrap(plist):
        if launch('bootstrap', 'system', plist).returncode:
            raise PermissionError('C11_MAC_ADMIN_REGISTRATION_SYSTEM_REFUSED')

    try:
        return register_checked(qualify=qualify_installed, query=readback, bootstrap=bootstrap)
    except (OSError, ValueError, TypeError, KeyError, plistlib.InvalidFileException) as exc:
        if type(exc) is PermissionError and str(exc).startswith('C11_MAC_ADMIN_'):
            raise
        raise PermissionError(_DENIED) from None
