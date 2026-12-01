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

# Production #125 inherited the seven-column legacy shape with a NOT NULL
# known flag and one row per symbol/end. The first resumed long-range page
# committed its bars, then the checkpoint update threw before pages 2 and 3.
legacy = CausalBars(':memory:')
legacy.db.executescript('''
    DROP TABLE IF EXISTS rpd_closed_sample;
    CREATE TABLE rpd_closed_sample (
      symbol TEXT NOT NULL, origin INTEGER NOT NULL, end_ms INTEGER NOT NULL,
      observed_ms INTEGER NOT NULL, known INTEGER NOT NULL, active INTEGER NOT NULL,
      score REAL, PRIMARY KEY(symbol,end_ms)
    );
''')
legacy.set_segment(SegmentStart(symbol, first, first))
legacy.record(symbol, FIVE, [
    ClosedBar(t, t+FIVE+250, 100, 104, 99, 101, 50, 5050)
    for t in range(first, late, FIVE)
])
with legacy.db:
    legacy.db.executemany('INSERT INTO rpd_closed_sample VALUES (?,?,?,?,?,?,?)', [
        (symbol, first, old-FIVE, old-FIVE+250, 0, 0, None),
        (symbol, first, old, visible+50, 1, 0, 0.25),
    ])
previous = tuple(legacy.db.execute('SELECT * FROM rpd_closed_sample ORDER BY end_ms'))
try:
    fresh_first = legacy.rpd_progress(symbol, old, visible).closed()
    legacy.rpd_progress(symbol, late, late+250)
except Exception as failure:
    raise AssertionError('RPD_LEGACY_SCHEMA_FIRST_PAGE_ADVANCE expected=successful_checkpoint; '
                         f'actual={type(failure).__name__}') from failure
expect(legacy.rpd_sample(symbol, old-FIVE, late+250) is None,
       'RPD_LEGACY_UNKNOWN_STAYS_UNKNOWN', None, legacy.rpd_sample(symbol, old-FIVE, late+250))
expect(legacy.rpd_sample(symbol, old, visible)==fresh_first,
       'RPD_LEGACY_LATER_SAMPLE_NOT_VISIBLE_EARLIER', fresh_first, legacy.rpd_sample(symbol, old, visible))
later = legacy.rpd_sample(symbol, old, visible+50)
expect(later is not None and later.known and later.last_long_score==0.25,
       'RPD_LEGACY_NEWEST_EXACT_VISIBLE_SAMPLE', 'original known row', later)
expect(tuple(legacy.db.execute('SELECT * FROM rpd_closed_sample ORDER BY end_ms'))==previous,
       'RPD_LEGACY_EXISTING_ROWS_UNCHANGED', 'original rows', 'row mutation')
print('C11_LEGACY_RPD_FIRST_PAGE_ADVANCE_PASS')

# Some already started #125 databases contain the six-column prior revision
# without a known flag: those records represent only known states.
compat = CausalBars(':memory:')
compat.set_segment(SegmentStart(symbol, first, first))
compat.db.executescript('''
    CREATE TABLE rpd_closed_sample (
      symbol TEXT NOT NULL, origin INTEGER NOT NULL, end_ms INTEGER NOT NULL,
      observed_ms INTEGER NOT NULL, active INTEGER NOT NULL, score REAL,
      PRIMARY KEY(symbol,origin,end_ms,observed_ms)
    );
''')
with compat.db:
    compat.db.execute('INSERT INTO rpd_closed_sample VALUES (?,?,?,?,?,?)',
                      (symbol, first, old, visible, 0, 0.25))
expect(compat.rpd_sample(symbol, old, visible-1) is None,
       'RPD_SIX_COLUMN_PRE_RECEIPT', None, compat.rpd_sample(symbol, old, visible-1))
saved_six = compat.rpd_sample(symbol, old, visible)
expect(saved_six is not None and saved_six.known and saved_six.last_long_score==0.25,
       'RPD_SIX_COLUMN_KNOWN_COMPATIBLE', 'original known row', saved_six)
expect(compat.rpd_sample(symbol, old+FIVE, late+250) is None,
       'RPD_SIX_COLUMN_NEVER_SUBSTITUTES_ANOTHER_CLOSE', None, compat.rpd_sample(symbol, old+FIVE, late+250))
print('C11_SIX_COLUMN_RPD_READ_COMPATIBILITY_PASS')
