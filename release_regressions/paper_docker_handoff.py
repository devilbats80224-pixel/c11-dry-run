"""Review a paper-only Docker handoff without minting a per-release Mac ticket.

This module has no CLI and no Docker start, signing, or state-writing capability.
Only the trusted host caller supplies the original scope, the approved paper
authorization, and actual independent verification results.
"""
from copy import deepcopy

from host_release_readiness import plan_paper_launch, require


def verified_handoff(ci, backup, current, rollback, offline, *, read_scope, authorizes):
    """Bind an inspected image to offline startup and same-account handoff."""
    ci, backup, current, offline = map(deepcopy, (ci, backup, current, offline))
    plan = plan_paper_launch(ci, backup, current, rollback)
    require(ci.get('attestation') == 'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED',
            'C11_DOCKER_HANDOFF_PROVENANCE_REQUIRED')
    require(all(doc.get('state') == 'EXACT_READONLY_RESTORE' for doc in (backup, current)),
            'C11_DOCKER_HANDOFF_RESTORE_REQUIRED')
    observed = deepcopy(read_scope())
    require(type(observed) is dict and bool(observed) and type(offline) is dict
            and offline.get('state') == 'NATIVE_OFFLINE_STARTUP_VERIFIED'
            and offline.get('dry_run') is True and offline.get('image') == plan['image']
            and offline.get('scope') == observed,
            'C11_DOCKER_HANDOFF_OFFLINE_PAPER_BINDING')
    request = dict(merged=plan['merged'], image=plan['image'], scope=observed,
                   ledger=current['ledger_binding'], dry_run=True)
    require(authorizes(deepcopy(request)) is True,
            'C11_DOCKER_HANDOFF_OWNER_AUTHORITY_REQUIRED')
    require(read_scope() == observed, 'C11_DOCKER_HANDOFF_SCOPE_CHANGED')
    return dict(plan, state='PAPER_DOCKER_HANDOFF_PLAN_NOT_STARTED')


def prepare_seal(ci, backup, current, rollback, offline, *, read_scope, authorizes,
                 verified_runtime, verified_catalog, now_ms):
    """Render bytes for a small read-only image layer after holder approval.

    The Docker operator must recheck the same verified image and authenticated
    authority before using any returned bytes. The artifact is not an OS
    authorization or a substitute for isolated final-image verification.
    """
    import hashlib
    import json
    import re
    import secrets

    held_scope = deepcopy(read_scope())
    plan = verified_handoff(ci,backup,current,rollback,offline,
                            read_scope=read_scope,authorizes=authorizes)
    require(type(held_scope) is dict and set(held_scope)=={'runtime_scope','history_quarantine'}
            and type(held_scope['runtime_scope']) is dict and bool(held_scope['runtime_scope'])
            and type(held_scope['history_quarantine']) is list
            and all(type(s) is str and s for s in held_scope['history_quarantine'])
            and len(set(held_scope['history_quarantine']))==len(held_scope['history_quarantine'])
            and held_scope==offline['scope']==read_scope(),
            'C11_DOCKER_HANDOFF_SCOPE_CHANGED')
    require(all(type(v) is str and re.fullmatch('[a-f0-9]{64}',v)
                for v in (verified_runtime,verified_catalog))
            and (verified_runtime,verified_catalog)==(offline.get('candidate_runtime'),offline.get('catalog_digest'))
            and type(now_ms) is int and now_ms>0,
            'C11_DOCKER_HANDOFF_BUILD_OR_CLOCK_MISMATCH')
    def canonical(value):
        return json.dumps(value,allow_nan=False,sort_keys=True,separators=(',',':')).encode('ascii')
    scope_hash=hashlib.sha256(canonical(held_scope)).hexdigest()
    proof=dict(schema='C11_DOCKER_PAPER_HANDOFF_V1',dry_run=True,
               candidate_runtime=verified_runtime,catalog_digest=verified_catalog,
               scope_digest=scope_hash,ledger_digest=current['ledger_binding'],
               nonce=secrets.token_hex(32),expires_ms=now_ms+120_000)
    record=canonical(dict(schema='C11_DOCKER_PAPER_ENVELOPE_V1',paper_record=proof,
                          history_quarantine=held_scope['history_quarantine']))
    require(len(record)<=8192 and len(canonical(proof))<=2048,'C11_DOCKER_HANDOFF_SEAL_TOO_BIG')
    return plan,record,hashlib.sha256(record).hexdigest()
