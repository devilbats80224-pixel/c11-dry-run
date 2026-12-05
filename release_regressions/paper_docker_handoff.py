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
