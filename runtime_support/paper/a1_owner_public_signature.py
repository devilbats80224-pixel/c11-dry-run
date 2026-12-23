"""Verify existing pinned public roles; no signing or enrollment authority."""
from hashlib import sha256
import re

DENIED='PAPER_OWNER_PUBLIC_ROLE_SIGNATURE_REFUSED'
ROLE_DOMAIN=b'C11/OPERATIONAL-SAME-ACCOUNT-ROLE/V1\x00'
POLICY_ROLE_DOMAIN=b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-ROLE/V1\x00'
GRANT_DOMAIN=b'C11/OPERATIONAL-SAME-ACCOUNT-SELECTED/V1\x00'
BOOT_DOMAIN=b'C11/OPERATIONAL-SAME-ACCOUNT-OWNER-BOOT/V1\x00'


def require(ok):
    if not ok:
        raise PermissionError(DENIED)


def _public_pin(value):
    require(type(value) is str and re.fullmatch(r'(?:[a-f0-9]{2})+',value) is not None)
    pin=bytes.fromhex(value)
    require(len(pin)==32 or (len(pin)==65 and pin[0]==4))
    return pin


def check_signature(pin, sig, message):
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, utils
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise PermissionError(DENIED) from exc
    try:
        require(type(sig) is str and re.fullmatch(r'(?:[a-f0-9]{2})+',sig) is not None)
        sig=bytes.fromhex(sig)
        if len(pin)==32:
            require(len(sig)==64)
            Ed25519PublicKey.from_public_bytes(pin).verify(sig,message)
        else:
            require(8<=len(sig)<=72)
            r,s=utils.decode_dss_signature(sig)
            require(r>0 and s>0 and utils.encode_dss_signature(r,s)==sig)
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),pin).verify(sig,message,ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature,ValueError) as exc:
        raise PermissionError(DENIED) from exc


def pinned_keys(trust, expected_sha, canonical):
    require(type(trust) is dict and set(trust)=={'schema','release_public_key','policy_public_key','scope_digest','ledger_digest'}
            and trust['schema']=='C11_STANDING_ENTRY_TRUST_V1'
            and sha256(canonical(trust)).hexdigest()==expected_sha)
    release,owner=(_public_pin(trust[k]) for k in ('release_public_key','policy_public_key'))
    require(release!=owner)
    return release,owner


def verify_role_signature(scope, release, owner):
    require(type(scope) is dict and set(scope)=={'role','signature','policy_signature'}
            and type(scope['role']) is str and re.fullmatch(r'(?:[a-f0-9]{2})+',scope['role']) is not None)
    role=bytes.fromhex(scope['role'])
    check_signature(release,scope['signature'],ROLE_DOMAIN+role)
    check_signature(owner,scope['policy_signature'],POLICY_ROLE_DOMAIN+role)
    return role


def verify_capsule_signatures(outer, release, owner):
    check_signature(release,outer['signature'],GRANT_DOMAIN+bytes.fromhex(outer['grant']))
    check_signature(owner,outer['boot_signature'],BOOT_DOMAIN+bytes.fromhex(outer['boot']))
