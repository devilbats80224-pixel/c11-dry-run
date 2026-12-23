"""Non-executable A1 selected policy enrollment checklist for owner review.

This validates the shape of independently acquired public facts, not their
authenticity, and never enrolls a key, configures a signer, or grants launch.
The plan's Vault ACL is defense in depth, not a domain restriction on signing.
Only the fixed owner controller may hold the principal; no client receives it.
"""
from hashlib import sha256
import re

POLICY_NAME = 'c11-a1-selected-policy'
DENY = 'C11_A1_SELECTED_POLICY_PLAN_REFUSED'
EXPECTED_CAPABILITIES = {
    'transit/sign/c11-a1-selected-policy': ['update'],
    'transit/sign/c11-a1-selected-release': ['deny'],
    'transit/keys/c11-a1-selected-policy': ['deny'],
    'transit/export/signing-key/c11-a1-selected-policy': ['deny'],
    'transit/backup/c11-a1-selected-policy': ['deny'],
}
POLICY_OPERATIONS = (
    'C11_OPERATIONAL_SAME_ACCOUNT_OWNER_ROLE_V1',
    'C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1',
    'C11_OPERATIONAL_SAME_ACCOUNT_OWNER_INSTANCE_V1',
)


def preflight(*, release_pin, policy_pin, policy_key, principal_capabilities):
    """Return a plan result only, without performing any privileged action."""
    fields = {'type', 'name', 'exportable', 'allow_plaintext_backup',
              'deletion_allowed', 'latest_version', 'min_encryption_version'}
    if not (
        all(type(pin) is str and re.fullmatch('[0-9a-f]{64}', pin)
            for pin in (release_pin, policy_pin))
        and release_pin != policy_pin
        and type(policy_key) is dict and set(policy_key) == fields
        and policy_key['type'] == 'ed25519' and policy_key['name'] == POLICY_NAME
        and all(policy_key[key] is False for key in (
            'exportable', 'allow_plaintext_backup', 'deletion_allowed'))
        and all(type(policy_key[key]) is int for key in (
            'latest_version', 'min_encryption_version'))
        and 0 < policy_key['min_encryption_version'] <= policy_key['latest_version'] < 2**31
        and type(principal_capabilities) is dict
        and principal_capabilities == EXPECTED_CAPABILITIES
    ):
        raise PermissionError(DENY)
    return {
        'enrollment_plan_valid': True,
        'enrollment_performed': False,
        'activation_authorized': False,
        'allowed_owner_operations': POLICY_OPERATIONS,
        'max_instance_seconds': 30,
    }


def check_independent_release(*, release_pin, policy_pin, wire, signature, approved_sha,
                              grant_wire, grant_signature, expected, host_cgroup, now_ms):
    """Fixed enrolled release-role signature preflight; never grants a policy operation.

    The protected controller loads the signatures, pins and exact expected
    binding, and independently observes the host cgroup. This is only the
    release-side precondition, not an enrollment or authorization operation.
    """
    if not (
        type(release_pin) is type(policy_pin) is bytes
        and len(release_pin) == len(policy_pin) == 32
        and release_pin != policy_pin
        and type(wire) is bytes and 0 < len(wire) <= 2048
        and type(signature) is bytes and len(signature) == 64
        and type(approved_sha) is str and sha256(wire).hexdigest() == approved_sha
        and type(grant_wire) is bytes and 0 < len(grant_wire) <= 4096
        and type(grant_signature) is bytes and len(grant_signature) == 64
    ):
        raise PermissionError(DENY)
    from binding import Hold, canonical
    from operational_selected_grant import ENROLLMENT_DOMAIN, verify as verify_grant
    from standing_release_receipt import _verify_signature
    bound = {'epoch','role','install_sha','reservation_sha','runtime','catalog',
             'scope_digest','state','ledger','journal','writer','control','old_image'}
    try:
        grant = verify_grant(grant_wire, grant_signature, release_key=release_pin,
                             expected=expected, cgroup=host_cgroup, now=now_ms)
        expected_wire = canonical({key: grant[key] for key in bound}
                                  | {'schema': 'C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1'})
        if not (
            wire == expected_wire and sha256(expected_wire).hexdigest() == approved_sha
            and _verify_signature(release_pin, signature, ENROLLMENT_DOMAIN+expected_wire) is True
        ):
            raise PermissionError(DENY)
    except (Hold, ValueError, TypeError, RecursionError):
        raise PermissionError(DENY) from None
    return True
