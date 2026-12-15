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


def current_policy_authorizer(*, read_policy, read_enrollment):
    """Look up current protected policy every time, including immediately before signing."""
    def authorize(ask):
        try:
            keys = {'operation','review_digest','release_pin','policy_pin','policy_digest',
                    'scope_digest','ledger_digest','policy_revision'}
            if (type(ask) is not dict or set(ask)!=keys or ask['operation']!='paper_only_cutover'
                    or type(ask['review_digest']) is not str or not re.fullmatch(r'[a-f0-9]{64}',ask['review_digest'])):
                return False
            policy, enrolled = read_policy(), read_enrollment()
            if (type(policy) is not dict or set(policy)!={'schema','state','policy_revision','ledger_digest','scope_digest'}
                    or policy['schema']!='PAPER_LAUNCH_POLICY_V1' or policy['state']!='active'
                    or type(enrolled) is not dict or enrolled.get('release_pin')==enrolled.get('policy_pin')):
                return False
            raw = json.dumps(policy,sort_keys=True,separators=(',',':')).encode('ascii')+b'\n'
            return (all(enrolled.get(k)==ask[k] for k in ('release_pin','policy_pin'))
                    and all(policy[k]==ask[k] for k in ('scope_digest','ledger_digest','policy_revision'))
                    and sha256(raw).hexdigest()==ask['policy_digest'])
        except (OSError, ValueError, KeyError, TypeError):
            return False
    return authorize


def installed_policy_authorizer():
    """Use only the actual protected :: standing.json and enrollment.json."""
    import os
    import sys

    from launcher_policy_relay import _assert_darwin_no_extended_acl, _read_protected_policy
    from mac_policy_boot import _BASE, _ENROLLMENT, read_enrollment

    if sys.platform != 'darwin':
        raise PermissionError('C11_INDEPENDENT_INSTALLED_POLICY_DARWIN_REQUIRED')

    def protected_read(fn, parts):
        fd = os.open('/',os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
        try:
            return fn(fd,parts,0,_assert_darwin_no_extended_acl)
        finally:
            os.close(fd)

    return current_policy_authorizer(
        read_policy=lambda: protected_read(_read_protected_policy,_BASE+('standing.json',)),
        read_enrollment=lambda: protected_read(read_enrollment,_ENROLLMENT))


def prepare_fresh_review(*, ci, backup, current, rollback, scope, predecessor,
                         candidate_runtime, catalog_digest, verify_artifact, read_zero_proof):
    """Bind a fresh-account review, never authorize, sign, stop, or start anything.

    The caller must independently read CI provenance, the before/current old
    ledger receipts, the deployed predecessor binding, and the frozen candidate
    ledger proof. This planning function is not an installed protected issuer.
    """
    plan=plan_paper_launch(ci,backup,current,rollback)
    require(plan['open']==0, 'C11_FRESH_HOST_INCUMBENT_NOT_FLAT')
    require(all(r.get('state')=='EXACT_READONLY_RESTORE' for r in (backup,current)),
            'C11_FRESH_HOST_OLD_BACKUP_TYPE')
    pins=('old_snapshot_receipt_sha','new_volume_identity','native_row_zero_proof_sha','publication_binding')
    roles=('ledger_identity','lock_identity','archive_identity')
    hexdigest=lambda v: type(v) is str and re.fullmatch(r'[a-f0-9]{64}',v)
    require(type(scope) is dict and set(scope)==set(pins+roles+('mode','dry_run','wallet_usdt','generation_floor'))
            and scope['mode']=='FRESH_PAPER_EPOCH_V1' and scope['dry_run'] is True
            and type(scope['wallet_usdt']) is int and scope['wallet_usdt']==1000
            and type(scope['generation_floor']) is int and 0<scope['generation_floor']<2**53
            and all(hexdigest(scope[k]) for k in pins)
            and all(type(scope[k]) is list and len(scope[k])==2
                    and all(type(x) is int and 0<x<2**64 for x in scope[k]) for k in roles)
            and len({tuple(scope[k]) for k in roles})==3
            and len({scope[k][0] for k in roles})==1, 'C11_FRESH_HOST_SCOPE_INVALID')
    require(scope['old_snapshot_receipt_sha']==digest(backup),'C11_FRESH_HOST_OLD_BACKUP_MISMATCH')
    require(type(predecessor) is dict and set(predecessor)=={'volume_identity','publication_binding','generation_floor','runtime_scope_sha'}
            and hexdigest(predecessor['volume_identity']) and hexdigest(predecessor['runtime_scope_sha'])
            and predecessor['volume_identity']!=scope['new_volume_identity']
            and predecessor['publication_binding']==scope['publication_binding']
            and type(predecessor['generation_floor']) is int
            and predecessor['generation_floor']==scope['generation_floor'], 'C11_FRESH_HOST_PREDECESSOR_MISMATCH')
    head, artifact=ci.get('head'),ci.get('github_artifact_digest')
    require(type(head) is str and re.fullmatch(r'[a-f0-9]{40}',head)
            and type(artifact) is str and re.fullmatch(r'sha256:[a-f0-9]{64}',artifact)
            and all(hexdigest(v) for v in (candidate_runtime,catalog_digest))
            and verify_artifact(ci)=='GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED', 'C11_FRESH_HOST_ARTIFACT_UNPROVEN')
    evidence=read_zero_proof(scope)
    expected_zero=dict(state='FRESH_NATIVE_EMPTY_READONLY',scope_digest=digest(scope),
                       volume_identity=scope['new_volume_identity'],proof_sha=scope['native_row_zero_proof_sha'],
                       wallet_usdt=1000,trades=0,orders=0,pending=0,held=0)
    require(type(evidence) is dict and evidence==expected_zero and all(type(evidence[k]) is int
            for k in ('wallet_usdt','trades','orders','pending','held')),'C11_FRESH_HOST_ZERO_PROOF_MISMATCH')
    return dict(state='FRESH_PAPER_REVIEW_NOT_AUTHORIZED',operation='paper_only_fresh_epoch',bindings=dict(
        scope_digest=digest(scope),candidate_runtime=candidate_runtime,catalog_digest=catalog_digest,
        ci_evidence=digest(ci),old_backup=digest(backup),predecessor_digest=digest(predecessor),
        proof_digest=digest(evidence),candidate_base_image=plan['image'],rollback_image=rollback))


def prepare_fresh_authorization_expectation(*, review, scope, policy, now_ms):
    """Map the independently reviewed scope to the worker's expected wire fields.

    The future protected broker must load both review and owner intent under
    its own trust and locks. This function never reads policy, signs, grants,
    spends a nonce, or uses the running service.
    """
    refused='C11_FRESH_HOST_OWNER_INTENT_MISMATCH'
    require(type(review) is dict and set(review)=={'state','operation','bindings'}
            and review['state']=='FRESH_PAPER_REVIEW_NOT_AUTHORIZED'
            and review['operation']=='paper_only_fresh_epoch',refused)
    b=review['bindings']
    require(type(b) is dict and set(b)=={'scope_digest','candidate_runtime','catalog_digest','ci_evidence',
                'old_backup','predecessor_digest','proof_digest','candidate_base_image','rollback_image'}
            and all(type(v) is str and re.fullmatch(
                r'sha256:[a-f0-9]{64}' if k.endswith('_image') else r'[a-f0-9]{64}',v)
                for k,v in b.items()),refused)
    require(type(scope) is dict and scope.get('dry_run') is True
            and type(scope.get('wallet_usdt')) is int and scope['wallet_usdt']==1000
            and scope.get('mode')=='FRESH_PAPER_EPOCH_V1' and digest(scope)==b['scope_digest']
            and scope.get('old_snapshot_receipt_sha')==b['old_backup'],refused)
    require(type(policy) is dict and set(policy)=={'schema','operation','state','review_digest',
            'scope_digest','policy_revision','owner_nonce','starts_ms','expires_ms'}
            and policy['schema']=='C11_PAPER_FRESH_EPOCH_OWNER_INTENT_V1'
            and policy['operation']==review['operation'] and policy['state']=='active'
            and policy['review_digest']==digest(review) and policy['scope_digest']==b['scope_digest']
            and type(policy['owner_nonce']) is str and re.fullmatch(r'[a-f0-9]{64}',policy['owner_nonce'])
            and type(policy['policy_revision']) is int and 0<policy['policy_revision']<2**53
            and type(now_ms) is int and all(type(policy[k]) is int for k in ('starts_ms','expires_ms'))
            and 0<=policy['starts_ms']<=now_ms<policy['expires_ms']<=policy['starts_ms']+120_000,refused)
    expected=dict(scope=json.loads(json.dumps(scope)),candidate_runtime=b['candidate_runtime'],
                  catalog_digest=b['catalog_digest'],ci_evidence=b['ci_evidence'],
                  rollback_image=b['rollback_image'],owner_nonce=policy['owner_nonce'],
                  policy_revision=policy['policy_revision'],policy_digest=digest(policy))
    return {'state':'FRESH_PAPER_EXPECTATION_NOT_AUTHORIZED','expected':expected}


def issue_fresh_protected_ticket(*, review, scope, read_protected_policy, read_enrolled_trust,
                                 clock_ms, sign_release, verify_signature):
    """Produce a fresh release only from trusted host capabilities.

    The protected caller independently obtains review and enrolled trust,
    and pins the signer. None are accepted from worker IPC. No signing key,
    policy or registry is opened here; deployment must provision that trust.
    """
    reason='C11_FRESH_PROTECTED_SIGNING_REFUSED'
    encode=lambda d:json.dumps(d,sort_keys=True,separators=(',',':')).encode('ascii')
    policy=read_protected_policy()
    trust=read_enrolled_trust()
    now=clock_ms()
    expected=prepare_fresh_authorization_expectation(review=review,scope=scope,
                                                       policy=policy,now_ms=now)['expected']
    require(type(trust) is dict and set(trust)=={'schema','release_public_key','policy_public_key','history_quarantine'}
            and trust['schema']=='C11_FRESH_DETACHED_TRUST_V1'
            and all(type(trust[k]) is str and re.fullmatch('(?:[0-9a-f]{64}|04[0-9a-f]{128})',trust[k])
                    for k in ('release_public_key','policy_public_key'))
            and trust['release_public_key']!=trust['policy_public_key']
            and type(trust['history_quarantine']) is list
            and all(type(v) is str and bool(v) for v in trust['history_quarantine'])
            and len(set(trust['history_quarantine']))==len(trust['history_quarantine']),reason)
    expiry=min(policy['expires_ms'],now+120_000)
    release=bytes.fromhex(trust['release_public_key'])
    fields={k:v for k,v in expected.items() if k!='scope'} | dict(schema='C11_PAPER_FRESH_EPOCH_RELEASE_V1',
                operation='paper_only_fresh_epoch',issuer=sha256(release).hexdigest(),
                scope_digest=digest(expected['scope']),issued_ms=now,expires_ms=expiry)
    ticket=encode(fields)
    packet=encode(dict(schema='C11_FRESH_EPOCH_ENVELOPE_PREFLIGHT_V1',release_pin=trust['release_public_key'],
                       expected=expected,ticket_hex=ticket.hex()))
    policy_pin,trust_digest=digest(policy),digest(trust)
    signature=sign_release(packet)
    checked=clock_ms()
    require(type(signature) is bytes and 8<=len(signature)<=72
            and type(checked) is int and now<=checked<expiry
            and digest(read_protected_policy())==policy_pin and digest(read_enrolled_trust())==trust_digest
            and verify_signature(ticket,signature,release) is True,reason)
    return dict(state='FRESH_PAPER_SIGNED_NOT_STARTED',expected=expected,ticket=ticket.hex(),
                signature=signature.hex(),enrolled_trust_sha=trust_digest)
