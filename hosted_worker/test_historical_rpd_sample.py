"""Exercise actual RPD storage and the two production historical readers."""
from types import SimpleNamespace as NS
from unittest.mock import patch

from causal_bars import CausalBars, ClosedBar, FIVE, SegmentStart
from feature_warmup import readiness
from nw5_entry import _rpd_status
from rpd_checkpoint import WARM


def expect(ok, case, expected, actual):
    if not ok:
        raise AssertionError(f'{case} expected={expected}; actual={actual}')


symbol = 'EXAMPLEUSDT'
pair = 'EXAMPLE/USDT:USDT'
first = 1795773600000
old = first + WARM * FIVE
late = old + FIVE
visible = old + 250
store = CausalBars(':memory:')
store.set_segment(SegmentStart(symbol, first, first))
store.record(symbol, FIVE, [
    ClosedBar(t, t+FIVE+250, 100, 104, 99, 101, 50, 5050)
    for t in range(first, late, FIVE)
])
earlier = store.rpd_progress(symbol, old, visible).closed()
checkpoint = store.rpd_progress(symbol, late, late+250)
before = tuple(store.db.iterdump())

expect(_rpd_status(store, symbol, old, visible)=='VETO',
       'NW5_HISTORICAL_RPD', 'VETO from the completed exact 5m sample',
       _rpd_status(store, symbol, old, visible))
expect(_rpd_status(store, symbol, old, visible-1)=='UNKNOWN',
       'NW5_HISTORICAL_RPD_BEFORE_RECEIPT', 'UNKNOWN', _rpd_status(store, symbol, old, visible-1))
expect(store.rpd_sample(symbol, old, late+250)==earlier,
       'RPD_OLDER_THAN_CHECKPOINT', earlier, store.rpd_sample(symbol, old, late+250))
expect(store.rpd_sample(symbol, old-FIVE, late+250) is None,
       'RPD_WARMUP_INCOMPLETE', None, store.rpd_sample(symbol, old-FIVE, late+250))
expect(store.rpd_sample(symbol, late+FIVE, late+FIVE+250) is None,
       'RPD_NO_NEWER_CLOCK_SUBSTITUTION', None, store.rpd_sample(symbol, late+FIVE, late+FIVE+250))
expect(tuple(store.db.iterdump())==before, 'RPD_READ_ONLY', 'unchanged database', 'database differs')

bot = NS(exchange=NS(markets={pair: {'info': {'onboardDate': first}}}))
candles = NS(update_nw=lambda *_:None, update_rpd=lambda *_:None)
policy = NS(bars=store, candles=candles, facts=NS(features=NS(warm=lambda *_:('KNOWN',None))))
with patch('feature_warmup.time.time_ns', return_value=(late+250)*1_000_000):
    _, found = readiness(bot, policy, pair, symbol, old, (ValueError,))
expect(found==earlier, 'WARMUP_HISTORICAL_RPD', earlier, found)
expect(store.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?', (symbol,)).fetchone()
       ==(checkpoint.pack(),), 'RPD_NO_CHECKPOINT_REWIND', 'unchanged newest checkpoint',
       'checkpoint differs')
print('C11_HISTORICAL_RPD_SAMPLE_PASS exact_causal_nw5_and_warmup')
