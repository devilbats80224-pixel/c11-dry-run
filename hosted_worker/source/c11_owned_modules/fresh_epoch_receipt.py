"""Non-operational fresh-epoch receipt verifier. Not imported by any launcher.

Trust pins, owner nonce enrollment, and expected scope must come from an
independent trusted authority. This module never issues or consumes anything.
A second call with the same challenge is NOT a replay fence; the integration
must supply a fresh challenge and atomically burn the nonce in durable storage.
"""
from hashlib import sha256
from binding import canonical, load
from standing_release_receipt import HASH, IMAGE, _verify_signature, _supported_pin

SCHEMA = 'C11_PAPER_FRESH_EPOCH_RELEASE_V1'
PURPOSE = 'paper_only_fresh_epoch'
POLICY_SCHEMA = 'C11_PAPER_FRESH_EPOCH_CURRENT_POLICY_V1'
_SCOPE = {
    'mode', 'dry_run', 'wallet_usdt', 'old_snapshot_receipt_sha', 'new_volume_identity',
    'ledger_identity', 'lock_identity', 'archive_identity', 'native_row_zero_proof_sha',
    'publication_binding', 'generation_floor',
}
_BINDINGS = {'scope_digest', 'candidate_runtime', 'catalog_digest', 'ci_evidence',
             'rollback_image', 'owner_nonce', 'policy_digest', 'policy_revision'}


def _digest(b):
    return sha256(b).hexdigest()


def valid_scope(s):
    if (type(s) is not dict or set(s) != _SCOPE or s['mode'] != 'FRESH_PAPER_EPOCH_V1'
            or s['dry_run'] is not True or type(s['wallet_usdt']) is not int or s['wallet_usdt'] != 1000
            or type(s['generation_floor']) is not int or not 0 < s['generation_floor'] < 2**53):
        return False
    for name in ('old_snapshot_receipt_sha', 'new_volume_identity', 'native_row_zero_proof_sha',
                 'publication_binding'):
        if type(s[name]) is not str or not HASH.fullmatch(s[name]):
            return False
    ids = []
    for name in ('ledger_identity', 'lock_identity', 'archive_identity'):
        v = s[name]
        if type(v) is not list or len(v) != 2 or any(type(x) is not int or not 0 < x < 2**64 for x in v):
            return False
        ids.append(tuple(v))
    return len(set(ids)) == 3 and len({v[0] for v in ids}) == 1


def inspect_signed_fresh_ticket(ticket, release_sig, release_key, expected, now_ms):
    """Verify immutable release intent; cannot confer current launch authority."""
    if (not _supported_pin(release_key) or type(expected) is not dict
            or set(expected) != (_BINDINGS - {'scope_digest'}) | {'scope'}
            or type(now_ms) is not int or not valid_scope(expected['scope'])):
        return None
    try:
        d = load(ticket, 8192)
        if (set(d) != _BINDINGS | {'schema', 'operation', 'issuer', 'issued_ms', 'expires_ms'}
                or ticket != canonical(d) or d['schema'] != SCHEMA or d['operation'] != PURPOSE
                or d['issuer'] != _digest(release_key) or d['scope_digest'] != _digest(canonical(expected['scope']))
                or any(d[k] != expected[k] for k in _BINDINGS - {'scope_digest'})
                or type(d['policy_revision']) is not int or not 0 < d['policy_revision']
                or type(expected['policy_revision']) is not int
                or not all(type(d[k]) is str and HASH.fullmatch(d[k])
                           for k in _BINDINGS - {'policy_revision', 'rollback_image'})
                or type(d['rollback_image']) is not str or not IMAGE.fullmatch(d['rollback_image'])
                or type(d['issued_ms']) is not int or type(d['expires_ms']) is not int
                or not 0 <= d['issued_ms'] <= now_ms < d['expires_ms'] <= d['issued_ms'] + 120_000
                or not _verify_signature(release_key, release_sig, ticket)):
            return None
        return d
    except (AttributeError, KeyError, TypeError, ValueError, UnicodeError, OSError):
        return None


def verify_fresh_policy_witness(ticket, d, challenge, status, policy_sig, policy_key, now_ms):
    """Check broker liveness for a prior independently verified release ticket."""
    if not _supported_pin(policy_key) or type(challenge) is not str or not HASH.fullmatch(challenge):
        return False
    try:
        ping = load(status, 4096)
        if (set(ping) != {'schema', 'operation', 'state', 'owner_nonce', 'ticket_sha256',
                          'challenge', 'observed_ms', 'expires_ms'}
                or status != canonical(ping) or ping['schema'] != POLICY_SCHEMA
                or ping['operation'] != PURPOSE or ping['state'] != 'active'
                or ping['owner_nonce'] != d['owner_nonce'] or ping['ticket_sha256'] != _digest(ticket)
                or ping['challenge'] != challenge or type(ping['observed_ms']) is not int
                or type(ping['expires_ms']) is not int
                or not d['issued_ms'] <= ping['observed_ms'] <= now_ms < ping['expires_ms'] <= d['expires_ms']
                or now_ms - ping['observed_ms'] > 5_000
                or not _verify_signature(policy_key, policy_sig, status)):
            return False
        return True
    except (AttributeError, KeyError, TypeError, ValueError, UnicodeError, OSError):
        return False


def verify_current_fresh_epoch(ticket, release_sig, release_key, expected, challenge,
                               status, policy_sig, policy_key, now_ms, owner_nonce_is_unspent):
    """Validate two signatures and the route only; caller still owns consumption and file proof."""
    if (not _supported_pin(release_key) or not _supported_pin(policy_key) or release_key == policy_key
            or type(expected) is not dict or set(expected) != (_BINDINGS - {'scope_digest'}) | {'scope'}
            or type(now_ms) is not int or type(challenge) is not str or not HASH.fullmatch(challenge)
            or not valid_scope(expected['scope'])):
        return False
    try:
        d = inspect_signed_fresh_ticket(ticket, release_sig, release_key, expected, now_ms)
        if d is None:
            return False
        if not verify_fresh_policy_witness(ticket,d,challenge,status,policy_sig,policy_key,now_ms):
            return False
        return owner_nonce_is_unspent(d['owner_nonce'], _digest(ticket)) is True
    except (AttributeError, KeyError, TypeError, ValueError, UnicodeError, OSError):
        return False


def verify_fresh_consumption(ticket,expected,status,signature,policy_key,*,started_ms,now_ms,challenge=None):
    """A committed broker receipt is immutable but belongs to this process lifetime only."""
    if (not _supported_pin(policy_key) or type(expected) is not dict
            or not valid_scope(expected.get('scope')) or type(started_ms) is not int or type(now_ms) is not int):
        return False
    try:
        d=load(status,4096)
        return (set(d)=={'schema','operation','owner_nonce','ticket_sha256','new_volume_identity',
                         'scope_digest','challenge','at_ms'}
                and status==canonical(d) and d['schema']=='C11_PAPER_FRESH_EPOCH_CONSUMED_V1'
                and d['operation']==PURPOSE and d['owner_nonce']==expected['owner_nonce']
                and d['ticket_sha256']==_digest(ticket)
                and d['new_volume_identity']==expected['scope']['new_volume_identity']
                and d['scope_digest']==_digest(canonical(expected['scope']))
                and type(d['challenge']) is str and HASH.fullmatch(d['challenge']) is not None
                and (challenge is None or challenge==d['challenge'])
                and type(d['at_ms']) is int and 0<=started_ms<=d['at_ms']<=now_ms
                and _verify_signature(policy_key,signature,status))
    except (TypeError,KeyError,ValueError,UnicodeError,OSError):
        return False
