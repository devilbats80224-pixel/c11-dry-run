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
print('C11_PACKAGED_PRIMARY_SIGNAL_PRESERVED_DURING_ENTRY_HOUR_FAILURE')
