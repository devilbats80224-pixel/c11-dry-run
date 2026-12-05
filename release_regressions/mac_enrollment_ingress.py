"""Narrow first-enrollment ingress for an independently authenticated Mac installer."""
from hashlib import sha256
import plistlib

from host_release_readiness import require
from mac_admin_registration import (
    APP, PAYLOAD, PLIST, PROGRAM, _matches_fixed_job,
    prepare_enrollment_packet, preview_enrollment_review,
)
from mac_enrollment_seal import first_install_review, verify_public_enrollment
from mac_first_enrollment_apply import apply_first_review
from mac_policy_boot import _BASE, _SIGNER


def enroll_from_native_review(*, read, current_scope, current_roles, authenticate_owner,
                              deposit, client_uid):
    """The trusted installer supplies OS auth, independent scope, and protected reads."""
    refused = 'C11_MAC_NATIVE_FIRST_ENROLLMENT_REFUSED'
    verifier_path = APP + '/Contents/MacOS/verify-pinned-signature'
    limit = 4 * 1024 * 1024

    def installed(path):
        return read(tuple(path[1:].split('/')), limit)

    def collect():
        files = {p: installed(p) for p in (PROGRAM, PLIST, PAYLOAD)}
        require(_matches_fixed_job(plistlib.loads(files[PLIST])), refused)
        signer, verifier = read(_SIGNER, limit), installed(verifier_path)
        policy_pin, release_pin = current_roles()
        return dict(package_files=files, review_scope=dict(current_scope()), client_uid=client_uid,
                    policy_pin=policy_pin, release_pin=release_pin, signer=signer, verifier=verifier)

    def plan(packet, inputs, record):
        verify_public_enrollment(
            packet=packet, current_admin_review=read(_BASE+('admin-review.json',), 1024),
            approve_record=record, actual_scope=inputs['review_scope'], signer=inputs['signer'],
            verifier=inputs['verifier'], current_role_pins=(inputs['release_pin'], inputs['policy_pin']),
        )
        return first_install_review(read, package_verifier=inputs['verifier'],
            package_verifier_pin=sha256(inputs['verifier']).hexdigest(),
            standing=packet['standing.json'], enrollment=packet['enrollment.json'])

    inputs = collect()
    request = preview_enrollment_review(**inputs)['request']
    review_packet = prepare_enrollment_packet(**inputs, verify_approval=lambda exact: exact == request)
    plan(review_packet, inputs, request)  # Validate first; the preview cannot publish.
    record = authenticate_owner(request.copy())
    require(type(record) is dict and record == request, refused)
    require(collect() == inputs, refused)
    packet = prepare_enrollment_packet(**inputs, verify_approval=lambda exact: exact == record)
    initial = plan(packet, inputs, record)
    payloads = {x['kind']: inputs['verifier'] if x['kind']=='verify-pinned-signature'
                else packet[x['kind']] for x in initial['objects']}

    def recheck(expected):
        return collect() == inputs and plan(packet, inputs, record) == expected

    return apply_first_review(initial, payloads, approve=lambda exact: exact == initial,
                              recheck=recheck, exclusive_transaction=deposit)
