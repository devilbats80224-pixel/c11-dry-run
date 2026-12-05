"""A narrow standing-policy issuance transaction; never starts or stops containers."""
from copy import deepcopy
from hashlib import sha256
import json

from host_release_readiness import require
from independent_release_review import (
    current_policy_authorizer, prepare_review, protected_issue_packet,
)
from launcher_policy_relay import prepare_verified_staged_release


def issue_standing_release(*, read_evidence, read_policy, read_enrollment, verify_artifact,
                           verify_ticket, independent_signer, publish_once, clock_ms, nonce):
    """Use only independently verified evidence, fixed policy, and typed capabilities.

    The trusted host broker supplies the evidence reader, signer transaction and
    exclusive protected publisher. An unprivileged request cannot supply those
    capabilities. The publisher must recheck scope and the ledger in its lock.
    """
    refused='C11_MAC_STANDING_ISSUANCE_REFUSED'
    active=deepcopy(read_policy())
    enrolled=deepcopy(read_enrollment())
    snapshot=deepcopy(read_evidence())
    require(type(snapshot) is dict and set(snapshot)=={
        'ci','backup','current','rollback','parent','native_image','candidate_runtime',
        'catalog_digest','owner_policy_since_ms','finish_checks_ms',
    },refused)
    review=prepare_review(**{
        k:deepcopy(v) for k,v in snapshot.items() if k not in ('owner_policy_since_ms','finish_checks_ms')
    },policy=active,verify_artifact=verify_artifact)

    def recheck():
        return read_policy()==active and read_enrollment()==enrolled and read_evidence()==snapshot

    authorize=current_policy_authorizer(read_policy=read_policy,read_enrollment=read_enrollment)
    require(recheck() is True,refused)
    packet=protected_issue_packet(review,release_pin=enrolled['release_pin'],
        policy_pin=enrolled['policy_pin'],base_ms=snapshot['owner_policy_since_ms'],
        checked_ms=snapshot['finish_checks_ms'],clock_ms=clock_ms(),ttl_ms=60_000,
        nonce=nonce,record_authorizes=authorize)
    require(recheck() is True,refused)
    signature=independent_signer(packet)
    require(recheck() is True,refused)
    ticket=bytes.fromhex(json.loads(packet)['ticket_hex'])
    staged=prepare_verified_staged_release(ticket,signature,expected=review['bindings'],
        release_key=bytes.fromhex(enrolled['release_pin']),now_ms=clock_ms(),verify_ticket=verify_ticket)
    require(recheck() is True and publish_once(staged,recheck) is True,refused)
    return {'state':'C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED',
            'staged_sha256':sha256(staged).hexdigest()}
