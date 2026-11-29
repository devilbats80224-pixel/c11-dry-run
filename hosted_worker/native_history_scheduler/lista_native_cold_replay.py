"""Use the installed retained prefix path on exact offline public LISTA minutes."""
from pathlib import Path
import sys
from types import SimpleNamespace as N

from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from lista_public_tape import CONFLICT_OPEN, END, START, read_grid

SYMBOL = 'LISTAUSDT'
CUTOFF = END - QUARTER
NOW = END + 68_000
# Fixture market metadata is deliberately older than the window. It is not
# presented as the venue's actual listing date or proof of original availability.
LISTING = START - 365 * 96 * QUARTER
fact = N(symbol=SYMBOL, pair='LISTA/USDT:USDT', origin=LISTING, boundary=END)
rows = read_grid(Path(sys.argv[1]))
by_open = {}
for row in rows:
    t = int(row[0])
    by_open[t] = ClosedBar(t, t + MINUTE, *(float(row[i]) for i in (1, 2, 3, 4, 5, 7)))
minutes = tuple(by_open[t] for t in range(CONFLICT_OPEN, CONFLICT_OPEN + QUARTER, MINUTE))
assert minutes[-1].close == 0.08689
# Only the two real different closes are under test; other fields describe
# the fixture candle, not purported unpublished observations.
old = ClosedBar(CONFLICT_OPEN, CONFLICT_OPEN + QUARTER, minutes[0].op,
                max(0.08686, *(x.high for x in minutes)),
                min(0.08686, *(x.low for x in minutes)), 0.08686,
                sum(x.volume for x in minutes), sum(x.quote for x in minutes))

store = CausalBars(':memory:')
AtrErCheckpoint(store)
owner = N(store=store, check_store=lambda: None,
          tap=N(current=lambda x: x is fact),
          cold_delivery_window=lambda: True, cold_delivery_allows=lambda x: x is fact)


def reject_network(*_):
    raise AssertionError('C11_LISTA_NATIVE_COLD_UNEXPECTED_EXTERNAL_FETCH')


lane = AutoColdAdmission(lambda: NOW, reject_network)
try:
    store.record(SYMBOL, MINUTE, tuple(by_open[t] for t in range(START, CUTOFF, MINUTE)))
    store.record(SYMBOL, QUARTER, (old,))
    assert store.segment(SYMBOL) is None, 'C11_LISTA_FIXTURE_NOT_BLANK'
    result = lane.offer_retained(owner, fact)
    assert result == 'AUTO_RETAINED_MINUTES_QUEUED', ('C11_LISTA_NATIVE_COLD_NOT_QUEUED', result)
    lane.tick(owner, prepare_only=True)
    source, prefix = lane.active[2].result(timeout=25)
    assert source.origin == START and prefix.rpd.next_open == CUTOFF
    assert {width for width, _ in prefix.atr} == {FIVE, QUARTER}
    derived = [bar for bar in prefix.quarters if bar.open_ms == CONFLICT_OPEN]
    assert len(derived) == 1 and derived[0].close == 0.08689
    lane.tick(owner, ready_only=True)
    proof = store.contract_segment(SYMBOL, LISTING, NOW)
    assert proof is not None and proof.open_ms == START, 'C11_LISTA_NATIVE_COLD_STATE_NOT_INSTALLED'
    assert store.range(SYMBOL, QUARTER, CONFLICT_OPEN, CONFLICT_OPEN + QUARTER, NOW) == (old,), (
        'C11_LISTA_OBSERVED_QUARTER_WAS_OVERWRITTEN')
    print('C11_LISTA_NATIVE_COLD_STATE_FROM_OFFICIAL_MINUTES_PRESERVES_OLD_QUARTER')
finally:
    lane.close()
    store.db.close()
