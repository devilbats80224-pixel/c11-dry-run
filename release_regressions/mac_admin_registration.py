"""Register an independently enrolled C11 system job; never install or start a Worker."""

import json
import os
import plistlib
import re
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
PAYLOAD = APP + '/Contents/Resources/paper-policy.pyz'
PLIST = '/Library/LaunchDaemons/' + LABEL + '.plist'
_DENIED = 'C11_MAC_ADMIN_TRUST_NOT_READY'


def prepare_idle_admin_review(package_files, *, verify_approval):
    """Build only the fixed daemon review, without a key, account, or release receipt."""
    paths = {'program_sha256':PROGRAM, 'plist_sha256':PLIST, 'payload_sha256':PAYLOAD}
    if (type(package_files) is not dict or package_files.keys() != set(paths.values())
            or any(type(x) is not bytes or not 0 < len(x) <= 4*1024*1024
                   for x in package_files.values())):
        raise PermissionError(_DENIED)
    review = dict(schema='C11_MAC_ADMIN_INSTALLED_REVIEW_V1')
    review.update({name:sha256(package_files[path]).hexdigest() for name,path in paths.items()})
    manifest = frame(review)
    request = dict(operation='install_fixed_paper_service_idle',
                   fixed_service_review_sha256=sha256(manifest).hexdigest(),
                   authorizes_dry_run=False)
    if verify_approval(request) is not True:
        raise PermissionError(_DENIED)
    return manifest


def prepare_enrollment_packet(*, package_files, review_scope, client_uid,
                              policy_pin, release_pin, signer, verifier, verify_approval):
    """Make protected-file inputs only after independent consent; no file writes or key generation."""
    from mac_policy_boot import parse_enrollment

    policy = dict(review_scope)
    if (policy.keys() != {'schema', 'state', 'policy_revision', 'scope_digest', 'ledger_digest'}
            or policy['schema'] != 'PAPER_LAUNCH_POLICY_V1' or policy['state'] != 'active'
            or type(policy['policy_revision']) is not int or policy['policy_revision'] <= 0
            or any(type(policy[k]) is not str or not re.fullmatch(r'[0-9a-f]{64}', policy[k])
                   for k in ('scope_digest', 'ledger_digest'))):
        raise PermissionError(_DENIED)
    paths = {'program_sha256': PROGRAM, 'plist_sha256': PLIST,
             'payload_sha256': APP+'/Contents/Resources/paper-policy.pyz'}
    if (type(package_files) is not dict or package_files.keys() != set(paths.values())
            or any(type(x) is not bytes or not 0 < len(x) <= 4*1024*1024
                   for x in (*package_files.values(), signer, verifier))):
        raise PermissionError(_DENIED)
    review = dict(schema='C11_MAC_ADMIN_INSTALLED_REVIEW_V1')
    review.update({name:sha256(package_files[path]).hexdigest() for name,path in paths.items()})
    enrollment = frame(dict(schema='C11_MAC_PAPER_ENROLLMENT_V1', client_uid=client_uid,
                            policy_pin=policy_pin, release_pin=release_pin,
                            signer_sha256=sha256(signer).hexdigest(),
                            verifier_sha256=sha256(verifier).hexdigest()))
    parse_enrollment(enrollment)
    manifest, standing = frame(review), frame(policy)
    # The protected enrollment and the Worker build consume different canonical
    # records, but must not collect (or allow independently retyping) different keys.
    # Export only public trust, not a release receipt, signature, or private key.
    worker_trust = frame(dict(schema='C11_STANDING_ENTRY_TRUST_V1', release_public_key=release_pin,
                              policy_public_key=policy_pin, scope_digest=policy['scope_digest'],
                              ledger_digest=policy['ledger_digest']))[:-1]  # Worker canonical JSON has no line terminator.
    request = dict(operation='register_fixed_paper_service', purpose='paper_simulation_only',
                   scope_sha256=sha256(standing).hexdigest(),
                   fixed_service_review_sha256=sha256(manifest).hexdigest(),
                   enrollment_sha256=sha256(enrollment).hexdigest(),
                   worker_public_trust_sha256=sha256(worker_trust).hexdigest())
    if verify_approval(request) is not True:
        raise PermissionError(_DENIED)
    # No candidate SHA, implementation revision, or time-limited release
    # receipt in the lasting scope. No raw signing key in any output.
    return {'admin-review.json':manifest, 'standing.json':standing, 'enrollment.json':enrollment,
            'standing_public_trust.json':worker_trust}


def preview_enrollment_review(**inputs):
    """Render the exact independent approval request, without issuing any approval."""
    requests = []
    def collect_only(request):
        requests.append(dict(request))
        return False
    try:
        prepare_enrollment_packet(**inputs,verify_approval=collect_only)
    except PermissionError as exc:
        if str(exc)!=_DENIED or len(requests)!=1:
            raise
    else:
        raise PermissionError(_DENIED)
    return dict(state='C11_ENROLLMENT_AWAITING_OWNER_REVIEW',
                authorizes_enrollment=False,authorizes_dry_run=False,request=requests[0])


def _matches_fixed_job(spec):
    exact = expected_mac_policy_service_spec()
    exact.pop('BundleProgram')
    exact['Program'] = PROGRAM
    return type(spec) is dict and spec == exact and spec['RunAtLoad'] is False


def qualify_dormant_registration(spec, *, reviewed, existing_state):
    # Registration only reserves the socket. No policy or release staged means
    # the service cannot sign a response or attach to the Worker.
    return reviewed is True and existing_state == () and _matches_fixed_job(spec)


def qualify_registration(spec, policy, expected, *, signature_verified):
    if (signature_verified is not True or not _matches_fixed_job(spec)
            or type(policy) is not dict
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
                ('payload', PAYLOAD, 262144)):
            body = read(tuple(path[1:].split('/')), limit)
            if sha256(body).hexdigest() != pins[label + '_sha256']:
                return False
            if label == 'plist':
                spec = plistlib.loads(body)
        present = []
        for name in ('standing.json', 'enrollment.json', 'staged.json'):
            try:
                os.lstat('/' + '/'.join(_BASE + (name,)))
            except FileNotFoundError:
                continue
            present.append(name)
        if qualify_dormant_registration(spec, reviewed=True, existing_state=tuple(present)):
            return True
        # A partial enrollment is never treated as idle; all active roles and
        # the exact signature must validate for the pre-existing active path.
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


def preview_fresh_operator_enrollment(*, review, scope, owner_intent, trust, now_ms,
                                      reviewed_artifacts, read_existing_registration):
    """Isolated, read-only administrator handoff; not a registration or key grant.

    reviewed_artifacts must arrive from independent artifact verification,
    not from the package requesting trust. An installed standing service is
    explicitly never considered absent or replaceable by this review.
    """
    from independent_release_review import digest,prepare_fresh_authorization_expectation
    expected=prepare_fresh_authorization_expectation(review=review,scope=scope,
                                                       policy=owner_intent,now_ms=now_ms)['expected']
    if (type(trust) is not dict or set(trust)!={'schema','release_public_key','policy_public_key','history_quarantine'}
            or trust['schema']!='C11_FRESH_DETACHED_TRUST_V1'
            or any(type(trust[k]) is not str or not re.fullmatch('04[0-9a-f]{128}',trust[k])
                   for k in ('release_public_key','policy_public_key'))
            or trust['release_public_key']==trust['policy_public_key']
            or type(trust['history_quarantine']) is not list
            or any(type(x) is not str or not x for x in trust['history_quarantine'])
            or len(set(trust['history_quarantine']))!=len(trust['history_quarantine'])):
        raise PermissionError(_DENIED)
    names={'service_artifact_sha256','native_release_signer_sha256','native_policy_signer_sha256',
           'native_verifier_sha256','fresh_registry_schema_sha256'}
    if (type(reviewed_artifacts) is not dict or set(reviewed_artifacts)!=names
            or any(type(v) is not str or not re.fullmatch('[0-9a-f]{64}',v) for v in reviewed_artifacts.values())):
        raise PermissionError(_DENIED)
    registered=read_existing_registration()
    if type(registered) is not dict or set(registered)!={'standing','fresh'} or registered['fresh']!='absent' \
       or registered['standing'] not in ('absent','present_preserve'):
        raise PermissionError(_DENIED)
    return dict(state='C11_FRESH_OPERATOR_REVIEW_NOT_REGISTERED',
                authorizes_enrollment=False,authorizes_dry_run=False,
                request=dict(operation='register_isolated_fresh_paper_realm',
                  purpose='paper_only_fresh_epoch',preserve_existing_registration=True,
                  reviewed_scope_sha256=digest(expected['scope']),owner_intent_sha256=expected['policy_digest'],
                  enrolled_public_trust_sha256=digest(trust),reviewed_artifacts=dict(reviewed_artifacts)))


def qualify_fresh_signed_package(bundle,*,read_admin_review,inspect_code_identity):
    """Verify separately signed fresh package bytes; does not install/register.

    Both callbacks are from the independently configured administrator. An
    unsigned/ad-hoc package or the old installed app cannot satisfy this proof.
    The verifier checks Apple Developer ID and pinned team for the actual bundle,
    not a string passed by the candidate.
    """
    from pathlib import Path
    from independent_release_review import digest
    reason='C11_FRESH_SIGNED_PACKAGE_NOT_QUALIFIED'
    identifier='org.pokadot.paper-fresh-release'
    program='Contents/MacOS/paper-fresh-release-policy'
    daemon='Contents/Library/LaunchDaemons/'+identifier+'.plist'
    names={'Contents/Info.plist',program,daemon,'Contents/Resources/fresh-policy.pyz',
           'Contents/MacOS/fresh-release-signer','Contents/MacOS/fresh-policy-signer',
           'Contents/MacOS/verify-pinned-signature'}
    root=Path(bundle)
    admin=read_admin_review()
    if (root.name!='PaperFreshRelease.app' or not root.is_dir() or root.is_symlink()
            or type(admin) is not dict or set(admin)!={'schema','label','team','files'}
            or admin['schema']!='C11_ADMIN_REVIEWED_FRESH_PACKAGE_V1' or admin['label']!=identifier
            or type(admin['team']) is not str or not re.fullmatch('[A-Z0-9]{10}',admin['team'])
            or type(admin['files']) is not dict or set(admin['files'])!=names
            or any(type(v) is not str or not re.fullmatch('[a-f0-9]{64}',v) for v in admin['files'].values())):
        raise PermissionError(reason)

    def snapshot():
        out={}
        for name in sorted(names):
            path=root
            for part in Path(name).parts:
                path/=part
                if path.is_symlink():
                    raise PermissionError(reason)
            if not path.is_file() or not 0<path.stat().st_size<=4*1024*1024:
                raise PermissionError(reason)
            body=path.read_bytes()
            if name.startswith('Contents/MacOS/') and not path.stat().st_mode&0o111:
                raise PermissionError(reason)
            if sha256(body).hexdigest()!=admin['files'][name]:
                raise PermissionError(reason)
            out[name]=body
        return out

    first=snapshot()
    info=plistlib.loads(first['Contents/Info.plist'])
    job=plistlib.loads(first[daemon])
    if (type(info) is not dict or info.get('CFBundleIdentifier')!=identifier
            or info.get('CFBundleExecutable')!='paper-fresh-release-policy'
            or type(job) is not dict or job.get('Label')!=identifier or job.get('BundleProgram')!=program
            or job.get('RunAtLoad') is not False or job.get('Disabled',False) is not False
            or 'Program' in job or 'ProgramArguments' in job
            or inspect_code_identity(root,expected_identifier=identifier,expected_team=admin['team']) is not True
            or read_admin_review()!=admin or snapshot()!=first):
        raise PermissionError(reason)
    return dict(state='C11_FRESH_SIGNED_PACKAGE_QUALIFIED_NOT_INSTALLED',
                publisher_identity_sha256=digest({'label':identifier,'team':admin['team']}),
                reviewed_files_sha256=digest(admin['files']),authorizes_enrollment=False,authorizes_dry_run=False)


def qualify_operator_signed_fresh_review(bundle,*,read_admin_review):
    """Use the existing strict Apple Developer ID verifier, with admin-pinned team."""
    from launcher_policy_relay import darwin_verify_helper_code_identity
    return qualify_fresh_signed_package(bundle,read_admin_review=read_admin_review,
        inspect_code_identity=lambda path,**pins:darwin_verify_helper_code_identity(str(path.absolute()),**pins))
