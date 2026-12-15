"""Order the fresh-paper preflight; this helper neither starts nor stops a service.

Callbacks must be closures around the same immutable, purpose-bound reviewed
ticket/scope and a independently trusted atomic nonce store. No supplied booleans,
synthetic keys or account state are treated as real production authority here.
"""
from copy import deepcopy
from hashlib import sha256

from bridge_protocol import Refused
from fresh_epoch_readonly import verify_fresh_epoch


def admit_fresh_epoch(root, lock_fd, scope, old_receipt, *, authorize, spend):
    """Authenticate, verify the locked target, then consume exactly once."""
    if authorize() is not True:
        return False
    try:
        verify_fresh_epoch(root, lock_fd, scope, old_receipt)
    except Refused:
        return False
    return spend() is True

def admit_signed_fresh_epoch(root, lock_fd, backup_receipt, *, ticket, signature, release_key,
                             installed_expected, challenge, status, status_signature, policy_key,
                             clock_ms, owner_nonce_is_unspent, consume_once):
    """Join authentic signed scope to the locked files and durable exact nonce.

    This is an isolated admission seam, not the protected host broker or the
    dispatch entrypoint. Trust pins, expected data, fresh challenge, current
    clock and durable registry must each be bound by that broker.
    """
    from binding import canonical
    from fresh_epoch_receipt import verify_current_fresh_epoch

    if type(ticket) is not bytes or type(installed_expected) is not dict:
        return False
    expected=deepcopy(installed_expected)
    def current():
        return verify_current_fresh_epoch(ticket,signature,release_key,expected,challenge,
            status,status_signature,policy_key,clock_ms(),owner_nonce_is_unspent)

    def consume():
        # Recheck signatures and temporal freshness after filesystem probes.
        # The registry atomically rechecks nonce, ticket and exact destination.
        if current() is not True:
            return False
        fresh=expected['scope']
        return consume_once(expected['owner_nonce'],sha256(ticket).hexdigest(),
                            fresh['new_volume_identity'],sha256(canonical(fresh)).hexdigest()) is True

    try:
        return admit_fresh_epoch(root,lock_fd,expected.get('scope'),backup_receipt,
                                 authorize=current,spend=consume)
    except (TypeError, ValueError, OSError):
        return False
