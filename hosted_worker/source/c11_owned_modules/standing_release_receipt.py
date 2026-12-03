"""Verify a delegated paper release receipt; does not issue authority or launch."""
from hashlib import sha256
import re

from binding import canonical, load
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SCHEMA = 'C11_PAPER_STANDING_RELEASE_V1'
HASH = re.compile(r'[0-9a-f]{64}')
IMAGE = re.compile(r'sha256:[0-9a-f]{64}')
HASH_BINDINGS = frozenset(('policy_digest', 'ledger_digest', 'scope_digest', 'candidate_runtime',
                           'catalog_digest', 'ci_evidence', 'backup_evidence'))
IMAGE_BINDINGS = frozenset(('parent_image', 'rollback_image', 'candidate_base_image'))
BINDINGS = HASH_BINDINGS | IMAGE_BINDINGS | {'policy_revision'}
FIELDS = BINDINGS | {'schema','operation','issuer','issued_ms','expires_ms',
                     'owner_policy_since_ms','finish_checks_ms','nonce'}


def verify(data, signature, trusted_public_key, expected, now_ms):
    """Expected bindings and the trust key must come from the trusted caller.

    Missing enrollment, an altered receipt or stale/revoked policy always fails
    closed. This is not a substitute for the existing one-shot writer lock.
    """
    if (type(now_ms) is not int or type(expected) is not dict or set(expected)!=BINDINGS
            or type(trusted_public_key) is not bytes or len(trusted_public_key)!=32
            or type(signature) is not bytes or len(signature)!=64):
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
        Ed25519PublicKey.from_public_bytes(trusted_public_key).verify(signature,data)
        return True
    except (ValueError,TypeError,KeyError,UnicodeError,InvalidSignature):
        return False
