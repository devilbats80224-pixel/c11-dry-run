"""Packaged native lock acceptance with two dummy releases, never a live ledger."""
import json
import os
from pathlib import Path
import runpy
import sqlite3
from contextlib import ExitStack, closing
from hashlib import sha256

from binding import Hold
from one_shot import StandingOneShot, native_ledger_binding
from outer_seed_lock import LEDGER, LOCK, ROOT, ScopedSeedFactory, mode
from paper_runtime import PaperState
from standing_release_gate import StandingReleaseGate
from release_stage import _prepare_standing_proof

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


def attempt(c, state, wrong_ledger=False, wrong_scope=False, manifest=None):
    manifest, catalog = manifest or c * 64, '5' * 64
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
    if wrong_scope:
        return StandingOneShot(scope, gate, manifest, catalog, clock, 'b' * 64), revoke
    return _prepare_standing_proof(gate, scope, manifest, catalog, clock, '3' * 64), revoke


def refusal(obj, state, expected):
    try:
        obj.consume(state)
    except Hold as exc:
        assert str(exc) == expected, (str(exc), expected)
    else:
        raise AssertionError('C11_STANDING_LOCK_REFUSAL_NOT_ENFORCED')


def marks():
    return sorted(ROOT.glob('c11-compatible-six.review-*.consumed'))


# First candidate sees A open. Old writer then closes A and buys B in the
# same SQLite file before cutover. Neither release may rewrite those results.
with PaperState() as state:
    with closing(sqlite3.connect(LEDGER)) as db, db:
        db.execute('CREATE TABLE fixture_positions (symbol TEXT PRIMARY KEY, is_open INTEGER, qty INTEGER)')
        db.execute("INSERT INTO fixture_positions VALUES ('A',1,7)")
    identity_at_preflight = native_ledger_binding()
    fixture_at_preflight = sha256(LEDGER.read_bytes()).hexdigest()
    obj, revoke = attempt('a', state)
    assert len(obj.consume(state)) == 64
    refusal(obj, state, 'C11_AUTHORIZATION_ALREADY_USED_OR_UNCERTAIN')
    revoke()

with PaperState():
    with closing(sqlite3.connect(LEDGER)) as db, db:
        db.execute("UPDATE fixture_positions SET is_open=0 WHERE symbol='A'")
        db.execute("INSERT INTO fixture_positions VALUES ('B',1,11)")

with PaperState() as state:
    assert native_ledger_binding() == identity_at_preflight, 'C11_STANDING_TRADE_CHANGED_ACCOUNT_IDENTITY'
    before_b = sha256(LEDGER.read_bytes()).hexdigest()
    assert before_b != fixture_at_preflight, 'C11_STANDING_TEST_CONTENT_DID_NOT_CHANGE'
    obj, revoke = attempt('b', state)
    assert len(obj.consume(state)) == 64
    refusal(obj, state, 'C11_AUTHORIZATION_ALREADY_USED_OR_UNCERTAIN')
    with closing(sqlite3.connect(LEDGER.as_uri() + '?mode=ro', uri=True)) as db:
        assert db.execute('SELECT * FROM fixture_positions ORDER BY symbol').fetchall() == [
            ('A',0,7), ('B',1,11)]
    assert sha256(LEDGER.read_bytes()).hexdigest() == before_b, 'C11_STANDING_CUTOVER_CHANGED_BOOK'
    revoke()
assert len(marks()) == 2 and all(len(json.loads(p.read_bytes())['approval_sha']) == 64 for p in marks())
print('C11_STANDING_NATIVE_LEDGER_ID_SURVIVES_INTERVENING_TRADES')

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

# Trace through the same native startup receipt and factory used by run_locked,
# not just the marker writer. Only the container's baked runtime can be bound.
from history_factory_admission import FactoryAdmission
from history_startup_receipt import consume_then_publish, require_claimed_live_receipt, Hold as HistoryHold
runtime = sha256(Path('/opt/c11_owned_modules/release_stage_runtime.json').read_bytes()).hexdigest()
(ROOT / 'causal-candles.sqlite').touch(mode=0o600)
class UntrustedStandingSubclass(StandingOneShot):
    pass

with PaperState() as state, ExitStack() as stack:
    try:
        consume_then_publish(object.__new__(UntrustedStandingSubclass), state, stack, FactoryAdmission(runtime))
    except HistoryHold as exc:
        assert str(exc) == 'HISTORY_ORIGINAL_ONE_SHOT_REQUIRED'
    else:
        raise AssertionError('C11_STANDING_HISTORY_FOREIGN_PROOF_ACCEPTED')
assert len(marks()) == 2
with PaperState() as state, ExitStack() as stack:
    obj, revoke = attempt('d', state, manifest=runtime)
    stack.callback(revoke)
    admission = FactoryAdmission(runtime)
    proof = consume_then_publish(obj, state, stack, admission)
    assert admission.precheck() is proof
    assert admission.claim() is proof
    require_claimed_live_receipt(proof)
    try:
        admission.claim()
    except HistoryHold as exc:
        assert str(exc) == 'HISTORY_LOCAL_RECEIPT_REPLAY_OR_REVOKED'
    else:
        raise AssertionError('C11_STANDING_HISTORY_REPLAY_ACCEPTED')

with PaperState() as state, ExitStack() as stack:
    obj, revoke = attempt('e', state, manifest=runtime)
    stack.callback(revoke)
    admission = FactoryAdmission(runtime)
    consume_then_publish(obj, state, stack, admission)
    context['state'] = 'revoked'
    try:
        admission.claim()
    except Hold as exc:
        assert str(exc) == 'C11_STANDING_RELEASE_NOT_CURRENT'
    else:
        raise AssertionError('C11_STANDING_HISTORY_FACTORY_IGNORED_REVOCATION')
    finally:
        context['state'] = 'active'
assert len(marks()) == 4
print('C11_STANDING_NATIVE_HISTORY_STARTUP_RECEIPT_PASS')
