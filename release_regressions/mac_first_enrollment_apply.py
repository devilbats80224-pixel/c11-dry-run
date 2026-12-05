"""Coordinate independently approved first installation; does not invoke sudo or launch."""
from hashlib import sha256

from host_release_readiness import require

ORDER = ('verify-pinned-signature', 'standing.json', 'enrollment.json')


def apply_first_review(review, payloads, *, approve, recheck, exclusive_transaction):
    """Invoke a trusted admin transaction only for exact, freshly reviewed bytes.

    The platform administrator, not a candidate argument or this module, must
    supply approval, protected recheck and exclusive write capabilities. A
    review receipt alone never enables startup. The receipt marker is last.
    """
    denied = 'C11_MAC_ENROLLMENT_APPLY_REFUSED'
    require(type(review) is dict and set(review)=={'state','authorizes_dry_run','objects'}
            and review['state']=='FIRST_INSTALL_REVIEW_ONLY'
            and review['authorizes_dry_run'] is False, denied)
    objects=review['objects']
    require(type(objects) is list and len(objects) in (2,3)
            and all(type(obj) is dict and set(obj)=={'kind','sha256','mode'} for obj in objects), denied)
    kinds=tuple(obj['kind'] for obj in objects)
    require(kinds in (ORDER, ORDER[1:]) and type(payloads) is dict and set(payloads)==set(kinds), denied)
    for obj in objects:
        kind=obj['kind']
        data=payloads[kind]
        mode=0o555 if kind==ORDER[0] else 0o444
        require(type(data) is bytes and 0<len(data)<=4*1024*1024
                and obj['sha256']==sha256(data).hexdigest() and obj['mode']==mode, denied)
    require(recheck(review) is True and approve(review) is True, denied)
    require(recheck(review) is True, denied)
    operations=tuple((obj['kind'], payloads[obj['kind']],obj['mode']) for obj in objects)
    require(exclusive_transaction(operations) is True, denied)
    return 'C11_MAC_PUBLIC_ENROLLMENT_COMMITTED_NOT_AUTHORIZED_TO_LAUNCH'
