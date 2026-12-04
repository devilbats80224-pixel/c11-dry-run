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
