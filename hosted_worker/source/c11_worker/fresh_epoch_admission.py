"""Order the fresh-paper preflight; this helper neither starts nor stops a service.

Callbacks must be closures around the same immutable, purpose-bound reviewed
ticket/scope and a independently trusted atomic nonce store. No supplied booleans,
synthetic keys or account state are treated as real production authority here.
"""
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
