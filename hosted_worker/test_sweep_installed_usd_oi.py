"""Packaged sweep evidence joins its own exact OI clocks, not live rank history."""
import json
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import patch

import numpy as np

from archived_routes import sweep_offer
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from closed_oi_value import DAY
from live_signal_evidence import RuntimeRouteEvidence, array_clock
from observer_store import ObserverStore

symbol = 'AKEUSDT'
pair = 'AKE/USDT:USDT'
end = 1793474100000
sweep = end-QUARTER
start = sweep-FIVE
now = end+1000
listing = end-10000*QUARTER


def bar(clock, width, low=.01128, high=.01175, close=.01163):
    return ClosedBar(clock-width, clock+100, close, high, low, close, 25, .25)


fives = tuple(bar(t, FIVE) for t in range(end-5*FIVE,end+FIVE,FIVE))
quarters = (bar(sweep-2*QUARTER, QUARTER, low=.011282),
            bar(sweep-QUARTER, QUARTER, low=.011300),
            bar(sweep, QUARTER, low=.011253, high=.011602, close=.011410),
            bar(end, QUARTER))
minutes = tuple(bar(t, MINUTE, close=.01154 if t<end else .01163)
                for t in range(start-9*MINUTE,end+MINUTE,MINUTE))


def inspect(case, *, signed=True):
    oi = ObserverStore(':memory:')
    bars = CausalBars(':memory:')
    # Archived AKE sweep clocks and rounded observed percent changes; use a
    # normalized USD base and controlled bar history before the target episode.
    amounts = ('119','120.386461','121.927935','121.930','121.93','121.931373')
    clocks = range(start-FIVE,end+FIVE,FIVE)
    assert len(clocks)==len(amounts)
    for E, amount in zip(clocks, amounts):
        value_at=E-FIVE
        for ts, value in ((value_at-DAY,'100'),(value_at,amount)):
            if case=='gap' and E==sweep and ts==value_at:
                continue
            seen=now+1 if case=='late' and E==end and ts==value_at else now
            wire=json.dumps([dict(symbol=symbol,timestamp=ts,sumOpenInterestValue=value)]).encode()
            oi.record_usd_oi(symbol,ts,ts,seen,seen,wire)
    if case=='conflict':
        ts=sweep-FIVE
        wire=json.dumps([dict(symbol=symbol,timestamp=ts,sumOpenInterestValue='99')]).encode()
        oi.record_usd_oi(symbol,ts,ts,now,now,wire)
    bars.record(symbol,MINUTE,minutes)
    bars.record(symbol,FIVE,fives)
    legacy=NS(episode=lambda *_: None if case=='positive' else start,
              span=lambda *_: (1,1), point=lambda *_: (1,1,Decimal('.99')))
    bot=NS(exchange=NS(markets={pair:dict(id=symbol,info=dict(onboardDate=listing))}),
           feed=NS(candidate=lambda _:NS(symbol=symbol)), observed_ranked=lambda _:signed,
           position_observer=NS(store=oi), policy=NS(bars=bars))

    def flags(rows,width):
        return array_clock(rows,width),np.ones(len(rows),dtype=bool),set()

    try:
        with patch.object(bars,'segment',return_value=NS(proven_at_ms=end-QUARTER,open_ms=listing)), \
             patch('live_signal_evidence.read_seeded',side_effect=lambda _s,_p,_o,w,_e,_a:fives if w==FIVE else quarters), \
             patch('live_signal_evidence.nw_flags',side_effect=flags), \
             patch('live_signal_evidence.alternate_events',return_value=()), \
             patch('live_signal_evidence.now_ms',return_value=now), \
             patch('archived_routes.rejected_break',return_value='KEEP'):
            basis=RuntimeRouteEvidence(legacy).sweep(bot,pair,now)
            return basis,sweep_offer(basis)
    finally:
        oi.db.close()
        bars.db.close()


basis,offer=inspect('positive')
assert offer is not None and offer.episode_start==start and offer.confirmed_sweep==sweep, (
    f'C11_SWEEP_INSTALLED_USD_OI_NOT_USED expected=AKE_original_sweep actual={offer}')
assert tuple(basis.oi_points[t] for t in (start,sweep,end))==tuple(map(Decimal,(
    '20.386461','21.927935','21.931373')))
for mode in ('gap','late','conflict'):
    assert inspect(mode)[1] is None, f'C11_SWEEP_USED_UNATTESTED_OI case={mode}'
assert inspect('positive',signed=False)[1] is None, 'C11_SWEEP_PUBLIC_VALUE_MUST_NOT_AUTHORIZE_LIVE_RANK'
print('C11_PACKAGED_SWEEP_READS_EXACT_USD_OI_BUT_NEEDS_SIGNED_RANK')
