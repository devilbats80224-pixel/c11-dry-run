"""An hour-context read must not erase an authenticated primary signal."""
from types import SimpleNamespace as N
from unittest.mock import patch
import sqlite3

from bridge_protocol import Refused
from entry_verdict_receipt import ACTIVE
from standalone_policy import StandalonePolicy

E = 1795883400000
PAIR = 'FOGO/USDT:USDT'
SYMBOL = 'FOGOUSDT'


def probe(error=None, *, signal=True, elapsed=0):
    now = [E + 8021]
    policy = object.__new__(StandalonePolicy)
    policy.slots = N(ready=True)
    result = {'valid_until_ms': E + 60000}
    calls = []

    def hour(_, symbol, end):
        calls.append((symbol, end))
        now[0] += elapsed
        if error is not None:
            raise error

    policy.candles = N(update_entry_hour=hour)
    policy.bars = N(inputs=lambda *a, **k: result if signal else None)
    state = [None]
    token = ACTIVE.set(state)
    try:
        with patch('time.time_ns', side_effect=lambda: now[0] * 1_000_000), \
                patch('standalone_policy.native_primary_read', return_value=(object(), object())):
            value = policy.primary_inputs(N(), PAIR, N(symbol=SYMBOL))
    finally:
        ACTIVE.reset(token)
    return value is result, state[0], calls


for error in (Refused('C11_PUBLIC_KLINE_RESPONSE'), sqlite3.OperationalError('synthetic transient write failure')):
    passed, reason, calls = probe(error)
    assert passed and reason is None and calls == [(SYMBOL, E)], (
        'C11_PRIMARY_SIGNAL_ERASED_BY_ENTRY_HOUR', type(error).__name__,
        'expected preserved authenticated signal', 'actual', passed, reason, calls)
assert probe() == (True, None, [(SYMBOL, E)])
assert probe(signal=False) == (False, None, [])
assert probe(elapsed=60000) == (False, 'NATIVE_READ_SCOPE_EXPIRED', [(SYMBOL, E)])
# Required signal evidence still cannot produce a decision if the actual
# primary handoff or computation fails.
def required_failure(lane):
    policy = object.__new__(StandalonePolicy)
    policy.slots = N(ready=True)
    failure = ValueError('fixture-content-must-not-leak')
    policy.bars = N(inputs=(lambda *_a, **_k: None))
    token = ACTIVE.set(marks := [None])
    try:
        options = (dict(side_effect=failure) if lane == 'handoff'
                   else dict(return_value=(object(), object())))
        with patch('time.time_ns', return_value=(E + 8021) * 1_000_000), \
                patch('standalone_policy.native_primary_read', **options), \
                patch.object(policy.bars, 'inputs', side_effect=failure), \
                patch('standalone_policy._LOG.warning') as warning:
            assert policy.primary_inputs(N(), PAIR, N(symbol=SYMBOL)) is None
            diagnostic = str(warning.call_args)
            assert 'INPUT_SHAPE_OR_COMPUTATION' in diagnostic
            assert 'fixture-content-must-not-leak' not in diagnostic
    finally:
        ACTIVE.reset(token)
    return marks[0]


assert required_failure('handoff') == 'NATIVE_EVIDENCE_HANDOFF_ERROR'
assert required_failure('features') == 'NATIVE_EVIDENCE_FEATURE_INPUT_ERROR'
print('C11_PACKAGED_PRIMARY_SIGNAL_PRESERVED_DURING_ENTRY_HOUR_FAILURE')
