"""NW5's historical USD OI input is separate from today's signed rank."""
import json
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import patch

from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE
from closed_oi_value import DAY
from nw5_entry import Nw5Evidence
from observer_store import ObserverStore

symbol = 'LYNUSDT'
pair = 'LYN/USDT:USDT'
end = 1793578200000
onboard = end - 10000 * FIVE
available = end + 1000
rows = (
    ClosedBar(end-2*FIVE, end-FIVE, 100, 102, 99, 101, 50, 5050),
    ClosedBar(end-FIVE, available, 101, 104, 100, 102, 50, 5100),
)


def inspect(case, *, signed=True, already=False):
    oi = ObserverStore(':memory:')
    bars = CausalBars(':memory:')
    # Public LYN magnitudes from the original E-5m and E-5m-24h.
    # Earlier negative and candle geometry are controlled regression inputs.
    previous = end-FIVE-DAY
    values = [
        (previous-FIVE, '100'), (previous, '8174948.755200'),
        (end-2*FIVE, '119'), (end-FIVE, '11400154.983240'),
    ]
    if case == 'negative':
        values[-1] = (end-FIVE, '8174948.755200')
    if case == 'gap':
        values.pop(0)
    for ts, amount in values:
        seen = available+1 if case == 'future' and ts == end-FIVE else available
        wire = json.dumps([dict(symbol=symbol, timestamp=ts, sumOpenInterest='1',
                                sumOpenInterestValue=amount)]).encode()
        oi.record_usd_oi(symbol, ts, ts, seen, seen, wire)
    if case == 'conflict':
        wire = json.dumps([dict(symbol=symbol, timestamp=end-FIVE,
                                sumOpenInterest='1', sumOpenInterestValue='10')]).encode()
        oi.record_usd_oi(symbol, end-FIVE, end-FIVE, available, available, wire)
    bars.record(symbol, MINUTE, [
        ClosedBar(t, available, 100, 104, 99, 102, 10, 1020)
        for t in range(end-10*MINUTE, end, MINUTE)
    ])
    # A legacy episode is absent for the positive (lease did not exist at
    # history clocks). For negatives a legacy lease cannot supply USD OI.
    legacy = NS(episode=lambda *_: None if case == 'positive' else end,
                span=lambda *_: (1, 1), point=lambda *_: (1, 1, Decimal('.21')))
    from unittest.mock import Mock
    candles = NS(update_rpd=Mock(), query=Mock())
    bot = NS(exchange=NS(markets={pair: dict(id=symbol, info=dict(onboardDate=onboard))}),
             feed=NS(candidate=lambda _: NS(symbol=symbol)), observed_ranked=lambda _: signed,
             observer=legacy, position_observer=NS(store=oi),
             entry_journal=NS(nw5_seen=lambda s, start: already and s == symbol and start == end),
             policy=NS(bars=bars, candles=candles))
    try:
        with patch.object(bars, 'segment', return_value=NS(proven_at_ms=end, open_ms=onboard)), \
             patch('nw5_entry.wall_ms', return_value=available), \
             patch('nw5_entry.read_seeded', return_value=rows), \
             patch('nw5_entry.nw_flags', return_value=((), (True, True), {end})), \
             patch('nw5_entry._rpd_status', return_value='PASS'), \
             patch('nw5_entry.rejected_break', return_value='KEEP'):
            return Nw5Evidence().read(bot, pair, available)
    finally:
        oi.db.close()
        bars.db.close()


result = inspect('positive')
assert result is not None and result.spell_start == end and result.keep, (
    f'C11_NW5_INSTALLED_USD_OI_NOT_USED expected=LYN_original_offer actual={result}')
for mode in ('negative', 'gap', 'future', 'conflict'):
    assert inspect(mode) is None, f'C11_NW5_USED_UNATTESTED_OR_NONPOSITIVE_OI case={mode}'
assert inspect('positive', signed=False) is None, 'C11_NW5_PUBLIC_VALUE_MUST_NOT_AUTHORIZE_LIVE_RANK'
assert inspect('positive', already=True) is None, 'C11_NW5_PUBLIC_VALUE_MUST_NOT_REUSE_CONSUMED_SPELL'
print('C11_PACKAGED_NW5_READS_EXACT_USD_OI_BUT_NEEDS_SIGNED_RANK')
