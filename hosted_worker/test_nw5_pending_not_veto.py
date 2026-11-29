"""A missing minute cannot consume the original first NW5 opportunity."""
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import patch

from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from nw5_entry import first_offer

# Drive the actual offer and original Closed5 test, after upstream NW and RPD
# have already proven a raw candidate. Exercise a non-15m decision clock.
quarter = 1795773600000
assert quarter % QUARTER == 0
end = quarter + FIVE
symbol = 'EXAMPLEUSDT'
available = end + 1000
rows = (
    ClosedBar(end-2*FIVE, end-FIVE, 100, 102, 99, 101, 50, 5050),
    ClosedBar(end-FIVE, available, 101, 103, 100, 102, 50, 5100),
)
observer = NS(point=lambda *_: (17, 1, Decimal('.21')))


def minute(t, veto):
    if t < end-5*MINUTE:
        return ClosedBar(t, available, 100, 104 if not veto else 103, 99, 101, 10, 1010)
    return ClosedBar(t, available, 101, 104, 100, 102, 10, 1020)


def offer(store, at):
    with patch('nw5_entry.nw_flags', return_value=((), (True, True), {end})),             patch('nw5_entry._rpd_status', return_value='PASS'):
        return first_offer(store, observer, symbol, end, end, at, rows)


for veto in (False, True):
    store = CausalBars(':memory:')
    start = end-10*MINUTE
    store.record(symbol, MINUTE, [minute(t, veto) for t in range(start+MINUTE, end, MINUTE)])
    pending = offer(store, available)
    assert pending is None, f'C11_NW5_MISSING_MINUTE expected=retryable_without_proposal actual={pending}'
    store.record(symbol, MINUTE, [minute(start, veto)])
    result = offer(store, available+1)
    assert result is not None and result.keep is not veto, (
        f'C11_NW5_KNOWN_CLOSED5 expected_keep={not veto} actual={result}')
    store.db.close()
print('C11_NW5_PENDING_NOT_VETO_PASS')
