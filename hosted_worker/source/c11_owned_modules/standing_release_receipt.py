"""Verify a delegated paper release receipt; does not issue authority or launch."""
from hashlib import sha256
import re

from binding import canonical, load

SCHEMA = 'C11_PAPER_STANDING_RELEASE_V1'
HASH = re.compile(r'[0-9a-f]{64}')
IMAGE = re.compile(r'sha256:[0-9a-f]{64}')
HASH_BINDINGS = frozenset(('policy_digest', 'ledger_digest', 'scope_digest', 'candidate_runtime',
                           'catalog_digest', 'ci_evidence', 'backup_evidence'))
IMAGE_BINDINGS = frozenset(('parent_image', 'rollback_image', 'candidate_base_image'))
BINDINGS = HASH_BINDINGS | IMAGE_BINDINGS | {'policy_revision'}
FIELDS = BINDINGS | {'schema','operation','issuer','issued_ms','expires_ms',
                     'owner_policy_since_ms','finish_checks_ms','nonce'}


def _supported_pin(key):
    # Format derives solely from the independently enrolled public-key pin,
    # never an algorithm name submitted by the release requester.
    return type(key) is bytes and (len(key)==32 or (len(key)==65 and key[0]==4))


def _verify_signature_impl(key, signature, data):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not _supported_pin(key) or type(signature) is not bytes:
        raise ValueError('C11_SIGNING_PIN_OR_SIGNATURE_BAD_FORMAT')
    if len(key)==32:
        if len(signature)!=64:
            raise ValueError('C11_ED25519_SIGNATURE_BAD_FORMAT')
        Ed25519PublicKey.from_public_bytes(key).verify(signature,data)
        return
    if not 8<=len(signature)<=72:
        raise ValueError('C11_P256_SIGNATURE_BAD_LENGTH')
    r,s=utils.decode_dss_signature(signature)
    if not r or not s or utils.encode_dss_signature(r,s)!=signature:
        raise ValueError('C11_P256_SIGNATURE_BAD_FORMAT')
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),key).verify(
        signature,data,ec.ECDSA(hashes.SHA256()))


def _verify_signature(key, signature, data):
    from cryptography.exceptions import InvalidSignature
    try:
        _verify_signature_impl(key, signature, data)
        return True
    except InvalidSignature:
        return False


def verify(data, signature, trusted_public_key, expected, now_ms):
    return verify_with_signature(data, signature, trusted_public_key, expected, now_ms,
                                 verify_signature=_verify_signature)


def verify_with_signature(data, signature, trusted_public_key, expected, now_ms, *,
                          verify_signature):
    """Expected bindings and the trust key must come from the trusted caller.

    Missing enrollment, an altered receipt or stale/revoked policy always fails
    closed. This is not a substitute for the existing one-shot writer lock.
    """
    if (type(now_ms) is not int or type(expected) is not dict or set(expected)!=BINDINGS
            or not _supported_pin(trusted_public_key)):
        return False
    try:
        d=load(data,8192)
        if set(d)!=FIELDS or data!=canonical(d):
            return False
        if (d['schema']!=SCHEMA or d['operation']!='paper_only_cutover'
                or d['issuer']!=sha256(trusted_public_key).hexdigest()):
            return False
        if (type(d['policy_revision']) is not int or type(expected['policy_revision']) is not int
                or d['policy_revision']<=0
                or any(d[k]!=expected[k] for k in BINDINGS)):
            return False
        if any(type(d[k]) is not str or not HASH.fullmatch(d[k]) for k in HASH_BINDINGS | {'nonce'}):
            return False
        if any(type(d[k]) is not str or not IMAGE.fullmatch(d[k]) for k in IMAGE_BINDINGS):
            return False
        approved,ready,issued,expires=(d[k] for k in (
            'owner_policy_since_ms','finish_checks_ms','issued_ms','expires_ms'))
        if (any(type(t) is not int for t in (approved,ready,issued,expires))
                or not 0<=approved<=ready<=issued<=now_ms<expires<=issued+900_000):
            return False
        return verify_signature(trusted_public_key, signature, data) is True
    except (ValueError,TypeError,KeyError,UnicodeError,OSError):
        return False


def verify_current_release(data, signature, release_key, expected, challenge,
                           status_data, status_signature, policy_key, now_ms):
    return verify_current_release_with_signature(data, signature, release_key, expected, challenge,
        status_data, status_signature, policy_key, now_ms, verify_signature=_verify_signature)


def verify_current_release_with_signature(data, signature, release_key, expected, challenge,
        status_data, status_signature, policy_key, now_ms, *, verify_signature):
    """Check separate fresh policy status for this exact release and challenge.

    Invoke at preflight and again with a new unpredictable challenge under the
    canonical writer lock. Both trust pins must come from independent enrollment;
    do not load them from a release package, caller data, or a CI artifact.
    This pure function cannot obtain policy status, grant authority, or start.
    """
    if (not _supported_pin(policy_key) or policy_key==release_key
            or type(challenge) is not str or not HASH.fullmatch(challenge)
            or not verify_with_signature(data,signature,release_key,expected,now_ms,
                                         verify_signature=verify_signature)):
        return False
    try:
        status=load(status_data,4096)
        if (type(status) is not dict or set(status)!={
                'schema','state','policy_revision','policy_digest','receipt_sha256',
                'challenge','observed_ms','expires_ms'} or canonical(status)!=status_data):
            return False
        if (status['schema']!='C11_PAPER_CURRENT_POLICY_V1' or status['state']!='active'
                or type(status['policy_revision']) is not int
                or status['policy_revision']!=expected['policy_revision']
                or status['policy_digest']!=expected['policy_digest']
                or status['receipt_sha256']!=sha256(data).hexdigest()
                or status['challenge']!=challenge):
            return False
        observed,expires=status['observed_ms'],status['expires_ms']
        if (type(observed) is not int or type(expires) is not int
                or not 0<=observed<=now_ms<expires<=observed+30_000):
            return False
        if observed<load(data,8192)['issued_ms']:
            return False
        return verify_signature(policy_key,status_signature,status_data) is True
    except (ValueError,TypeError,KeyError,UnicodeError,OSError):
        return False
