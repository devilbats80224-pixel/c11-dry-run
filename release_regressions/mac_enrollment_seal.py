"""Read-only verification of one protected public enrollment plan. Does not write."""
from hashlib import sha256
import json
import re

from host_release_readiness import require
from launcher_policy_relay import frame
from mac_policy_boot import parse_enrollment


def verify_public_enrollment(*, packet, current_admin_review, approve_record, actual_scope,
                            signer, verifier, current_role_pins):
    """Caller supplies independently authenticated administrator review, not a candidate flag."""
    denied = 'C11_MAC_ENROLLMENT_PUBLIC_PLAN_MISMATCH'
    files = {'admin-review.json','standing.json','enrollment.json','standing_public_trust.json'}
    require(type(packet) is dict and set(packet)==files
            and all(type(raw) is bytes and 0<len(raw)<=8192 for raw in packet.values()), denied)
    require(packet['admin-review.json']==current_admin_review, denied)
    admin = json.loads(current_admin_review)
    require(type(admin) is dict and set(admin)=={'schema','program_sha256','plist_sha256','payload_sha256'}
            and admin['schema']=='C11_MAC_ADMIN_INSTALLED_REVIEW_V1', denied)
    scope = json.loads(packet['standing.json'])
    require(type(scope) is dict and set(scope)=={'schema','state','policy_revision','ledger_digest','scope_digest'}
            and scope==actual_scope and scope['schema']=='PAPER_LAUNCH_POLICY_V1' and scope['state']=='active'
            and frame(scope)==packet['standing.json'], denied)
    enrollment = parse_enrollment(packet['enrollment.json'])
    require((enrollment['release_pin'],enrollment['policy_pin'])==current_role_pins
            and type(signer) is bytes and sha256(signer).hexdigest()==enrollment['signer_sha256']
            and type(verifier) is bytes and sha256(verifier).hexdigest()==enrollment['verifier_sha256'], denied)
    public = frame(dict(schema='C11_STANDING_ENTRY_TRUST_V1',
                 release_public_key=enrollment['release_pin'],policy_public_key=enrollment['policy_pin'],
                 scope_digest=scope['scope_digest'],ledger_digest=scope['ledger_digest']))[:-1]
    require(packet['standing_public_trust.json']==public, denied)
    expect = dict(operation='register_fixed_paper_service',purpose='paper_simulation_only',
        scope_sha256=sha256(packet['standing.json']).hexdigest(),
        fixed_service_review_sha256=sha256(current_admin_review).hexdigest(),
        enrollment_sha256=sha256(packet['enrollment.json']).hexdigest(),
        worker_public_trust_sha256=sha256(public).hexdigest())
    require(type(approve_record) is dict and approve_record==expect, denied)
    return 'READY_TO_INSTALL_PUBLIC_TRUST_NOT_AUTHORIZED_TO_LAUNCH'


def verify_fixed_bundle(read, packet, *, independently_approved, actual_scope, current_role_pins):
    """Validate the protected fixed bundle before committing enrollment; never write."""
    import plistlib

    from mac_admin_registration import PROGRAM, PAYLOAD, PLIST, _matches_fixed_job
    from mac_policy_boot import _BASE, _SIGNER, _VERIFIER

    denied = 'C11_MAC_ENROLLMENT_FIXED_BUNDLE_NOT_READY'
    try:
        current_review = read(_BASE+('admin-review.json',), 1024)
        expected = json.loads(current_review)
        if frame(expected) != current_review:
            raise PermissionError(denied)
        for role, path, limit in (('program', PROGRAM, 4*1024*1024),
                                  ('payload', PAYLOAD, 262144), ('plist', PLIST, 8192)):
            raw = read(tuple(path[1:].split('/')), limit)
            if sha256(raw).hexdigest() != expected[role+'_sha256']:
                raise PermissionError(denied)
            if role == 'plist' and not _matches_fixed_job(plistlib.loads(raw)):
                raise PermissionError(denied)
        return verify_public_enrollment(packet=packet,current_admin_review=current_review,
            approve_record=independently_approved,actual_scope=actual_scope,
            signer=read(_SIGNER,4*1024*1024),verifier=read(_VERIFIER,4*1024*1024),
            current_role_pins=current_role_pins)
    except (OSError, KeyError, TypeError, ValueError, plistlib.InvalidFileException):
        raise PermissionError(denied) from None


def first_install_review(read, *, package_verifier, package_verifier_pin, standing, enrollment):
    """Build an administrator review of only missing fixed public files; no writes."""
    from mac_policy_boot import _BASE, _VERIFIER

    refused='C11_MAC_ENROLLMENT_FIRST_INSTALL_REFUSED'
    limit=4*1024*1024
    def missing(parts, size):
        try:
            return False, read(parts,size)
        except FileNotFoundError:
            return True, None

    try:
        if type(package_verifier) is not bytes or not 0<len(package_verifier)<=limit:
            raise PermissionError(refused)
        seen=sha256(package_verifier).hexdigest()
        if seen!=package_verifier_pin or seen!=parse_enrollment(enrollment)['verifier_sha256']:
            raise PermissionError(refused)
        policy=json.loads(standing)
        if (type(policy) is not dict or frame(policy)!=standing or
                set(policy)!={'schema','state','policy_revision','scope_digest','ledger_digest'}
                or policy['schema']!='PAPER_LAUNCH_POLICY_V1' or policy['state']!='active'
                or type(policy['policy_revision']) is not int or policy['policy_revision']<=0
                or any(type(policy[k]) is not str or not re.fullmatch('[a-f0-9]{64}',policy[k])
                       for k in ('scope_digest','ledger_digest'))):
            raise PermissionError(refused)
        for name in ('standing.json','enrollment.json','staged.json','issuance-review.json'):
            if not missing(_BASE+(name,),65536)[0]:
                raise PermissionError(refused)
        absent, body=missing(_VERIFIER,limit)
        if not absent and body!=package_verifier:
            raise PermissionError(refused)
        entries=[('verify-pinned-signature',package_verifier,0o555)] if absent else []
        # Enrollment is a last marker, never install / update an active release
        # receipt and never grant activation from this public review.
        entries.extend([('standing.json',standing,0o444),('enrollment.json',enrollment,0o444)])
        return dict(state='FIRST_INSTALL_REVIEW_ONLY',authorizes_dry_run=False,
            objects=[dict(kind=name,sha256=sha256(body).hexdigest(),mode=mode)
                     for name,body,mode in entries])
    except (OSError, KeyError, TypeError, ValueError):
        raise PermissionError(refused) from None
