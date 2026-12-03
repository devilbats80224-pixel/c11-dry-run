"""Packaged native lock acceptance with two dummy releases, never a live ledger."""
import json
import os
from pathlib import Path
import runpy
from hashlib import sha256

from binding import Hold
from one_shot import StandingOneShot, native_ledger_binding
from outer_seed_lock import LEDGER, LOCK, ROOT, ScopedSeedFactory, mode
from paper_runtime import PaperState
from standing_release_gate import StandingReleaseGate

assert mode() == 'tmpfs' and os.getuid() == 1000
assert not LEDGER.exists() and not LOCK.exists()
LEDGER.touch(mode=0o600)
f = runpy.run_path(str(Path(__file__).with_name('test_standing_release_receipt.py')))
clock = lambda: f['now']
context = {'state': 'active', 'count': 0, 'revoked_after': None}


def exchange(challenge, digest):
    context['count'] += 1
    status = context['state']
    if context['revoked_after'] == context['count']:
        status = 'revoked'
    payload = f['raw'](dict(f['witness'], challenge=challenge, state=status, receipt_sha256=digest))
    return payload, f['policy_authority'].sign(payload)


def attempt(c, state, wrong_ledger=False, wrong_scope=False):
    manifest, catalog = c * 64, '5' * 64
    scope = ScopedSeedFactory(review_catalog=ROOT / 'fixture-only', review_pin=catalog,
                              runtime_manifest_sha=manifest, expected_manifest_sha=manifest,
                              isolated_test=True)
    revoke = scope.activate(state)
    expected = dict(f['bind'], candidate_runtime=manifest, catalog_digest=catalog,
                    ledger_digest=('9' * 64 if wrong_ledger else native_ledger_binding()),
                    candidate_base_image='sha256:' + c * 64)
    data = f['raw'](dict(f['case'], **expected, nonce=c * 64))
    gate = StandingReleaseGate(data, f['private'].sign(data), f['public'], expected, f['policy_key'],
                               exchange, clock)
    return StandingOneShot(scope, gate, manifest, catalog, clock,
                           ('b' if wrong_scope else '3') * 64), revoke


def refusal(obj, state, expected):
    try:
        obj.consume(state)
    except Hold as exc:
        assert str(exc) == expected, (str(exc), expected)
    else:
        raise AssertionError('C11_STANDING_LOCK_REFUSAL_NOT_ENFORCED')


def marks():
    return sorted(ROOT.glob('c11-compatible-six.review-*.consumed'))


for d in ('a', 'b'):
    with PaperState() as state:
        obj, revoke = attempt(d, state)
        proof = obj.consume(state)
        assert len(proof) == 64
        refusal(obj, state, 'C11_AUTHORIZATION_ALREADY_USED_OR_UNCERTAIN')
        revoke()
assert len(marks()) == 2 and all(len(json.loads(p.read_bytes())['approval_sha']) == 64 for p in marks())

with PaperState() as state:
    for args, expected in (
        ({'wrong_ledger': True}, 'C11_STANDING_CANONICAL_BINDING_MISMATCH'),
        ({'wrong_scope': True}, 'C11_STANDING_CANONICAL_BINDING_MISMATCH'),
    ):
        obj, revoke = attempt('c', state, **args)
        refusal(obj, state, expected)
        revoke()
    obj, revoke = attempt('c', state)
    context['revoked_after'] = context['count'] + 2
    refusal(obj, state, 'C11_STANDING_RELEASE_NOT_CURRENT')
    revoke()
assert len(marks()) == 2
print('C11_STANDING_TWO_RELEASES_NATIVE_LOCK_REVOKED_BEFORE_CONSUME')
