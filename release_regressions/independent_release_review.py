"""Bind typed local release evidence for a separately protected signer.

This planning API does not stage or sign anything. A trusted caller must supply
owner-enrolled policy, independent restore receipts, actual candidate identity,
and the protected-main verifier. No CLI accepts user-supplied trust or a pass flag.
"""
import json
from hashlib import sha256
import re

from host_release_readiness import plan_paper_launch, require


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode('ascii')).hexdigest()


def prepare_review(*, ci, backup, current, policy, rollback, parent, native_image,
                   candidate_runtime, catalog_digest, verify_artifact):
    plan = plan_paper_launch(ci, backup, current, rollback)
    require(plan['image'] == native_image and parent == rollback, 'C11_RELEASE_REVIEW_IMAGE_MISMATCH')
    require(all(type(k) is dict and k.get('state')=='EXACT_READONLY_RESTORE' for k in (backup,current)),
            'C11_RELEASE_REVIEW_WRONG_RESTORE_TYPE')
    require(type(policy) is dict and set(policy)=={'schema','state','policy_revision','ledger_digest','scope_digest'}
            and policy['schema']=='PAPER_LAUNCH_POLICY_V1' and policy['state']=='active'
            and type(policy['policy_revision']) is int and policy['policy_revision']>0
            and policy['ledger_digest']==current['ledger_binding'], 'C11_RELEASE_REVIEW_POLICY_MISMATCH')
    require(all(type(v) is str and re.fullmatch(r'[a-f0-9]{64}',v)
                for v in (candidate_runtime,catalog_digest,policy['scope_digest'])),
            'C11_RELEASE_REVIEW_HASH_INVALID')
    head, artifact = ci.get('head'), ci.get('github_artifact_digest')
    require(type(head) is str and re.fullmatch(r'[a-f0-9]{40}',head)
            and type(artifact) is str and re.fullmatch(r'sha256:[a-f0-9]{64}',artifact),
            'C11_RELEASE_REVIEW_GITHUB_PINS_MISSING')
    require(verify_artifact(ci)=='GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED',
            'C11_RELEASE_REVIEW_INDEPENDENT_PROVENANCE_MISSING')
    # Worker checks the same canonical active policy including the host newline.
    policy_bytes=json.dumps(policy,sort_keys=True,separators=(',',':')).encode('ascii')+b'\n'
    return dict(state='PAPER_RELEASE_REVIEW_NOT_AUTHORIZED', bindings={
        'policy_revision':policy['policy_revision'], 'policy_digest':sha256(policy_bytes).hexdigest(),
        'ledger_digest':policy['ledger_digest'], 'scope_digest':policy['scope_digest'],
        'candidate_runtime':candidate_runtime, 'catalog_digest':catalog_digest,
        'ci_evidence':digest(ci), 'backup_evidence':digest(backup), 'parent_image':parent,
        'candidate_base_image':native_image, 'rollback_image':rollback})


def protected_issue_packet(review, *, release_pin, policy_pin, base_ms, checked_ms, clock_ms,
                           ttl_ms, nonce, record_authorizes):
    """Read-only construction. The protected caller must itself verify a real policy record."""
    from mac_policy_boot import _valid_p256_point

    need = 'C11_INDEPENDENT_ISSUANCE_POLICY_REQUIRED'
    require(type(review) is dict and set(review)=={'state','bindings'}
            and review['state']=='PAPER_RELEASE_REVIEW_NOT_AUTHORIZED', need)
    require(type(review['bindings']) is dict, need)
    b = review['bindings'].copy()
    images = {'parent_image','rollback_image','candidate_base_image'}
    digests = {'policy_digest','ledger_digest','scope_digest','candidate_runtime',
               'catalog_digest','ci_evidence','backup_evidence'}
    require(set(b)==images|digests|{'policy_revision'}
            and all(type(b[k]) is str and re.fullmatch(r'sha256:[a-f0-9]{64}',b[k]) for k in images)
            and all(type(b[k]) is str and re.fullmatch(r'[a-f0-9]{64}',b[k]) for k in digests)
            and type(b['policy_revision']) is int and b['policy_revision']>0
            and b['parent_image']==b['rollback_image']!=b['candidate_base_image'], need)
    require(release_pin!=policy_pin and all(type(x) is str and re.fullmatch(r'04[a-f0-9]{128}',x)
            and _valid_p256_point(x) for x in (release_pin,policy_pin)), need)
    require(all(type(t) is int for t in (base_ms,checked_ms,clock_ms,ttl_ms))
            and 0<=base_ms<=checked_ms<=clock_ms and 0<ttl_ms<=900_000
            and type(nonce) is str and re.fullmatch(r'[a-f0-9]{64}',nonce), need)
    audit=dict(operation='paper_only_cutover',review_digest=digest(review),release_pin=release_pin,
               policy_pin=policy_pin,policy_digest=b['policy_digest'],scope_digest=b['scope_digest'],
               ledger_digest=b['ledger_digest'],policy_revision=b['policy_revision'])
    require(record_authorizes(audit) is True, need)
    fields=dict(b,schema='C11_PAPER_STANDING_RELEASE_V1',operation='paper_only_cutover',
                issuer=sha256(bytes.fromhex(release_pin)).hexdigest(),issued_ms=clock_ms,
                expires_ms=clock_ms+ttl_ms,owner_policy_since_ms=base_ms,finish_checks_ms=checked_ms,
                nonce=nonce)
    ticket=json.dumps(fields,sort_keys=True,separators=(',',':')).encode('ascii')
    packet=dict(schema='C11_PROTECTED_INDEPENDENT_ISSUANCE_V1',release_pin=release_pin,
                expected=b,ticket_hex=ticket.hex())
    return json.dumps(packet,sort_keys=True,separators=(',',':')).encode('ascii')
