"""Mature position ATR/ER: derive only from original-deadline closed minutes."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as N
p=Path(__file__).parent
sys.path[:0]=[str(p/'source/c11_owned_modules'),str(p/'source/c11_worker'),
              str(p/'source/c11_worker/ports'),str(p.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q  # noqa:E402
from atr_er_checkpoint import AtrErCheckpoint  # noqa:E402
from atr_er_state import advance,new_atr  # noqa:E402
from closed_minute_basis import project_closed_minutes  # noqa:E402

SYMBOL='SYNTHUSDT'
E=900*Q
start=E-Q
as_of=E+M-1
origin=start-401*Q

def case(mode):
    bars=CausalBars(':memory:')
    ck=AtrErCheckpoint(bars)
    proof=N(symbol=SYMBOL,open_ms=origin,proven_at_ms=origin)
    immutable=new_atr()
    for t in range(origin,start,Q):
        advance(immutable, ClosedBar(t,t+Q,101.,103.,98.,100.+(t//Q)%3,5.,500.), Q)
    with bars.db:
        if mode!='missing-anchor':
            bars.db.execute('INSERT INTO atr_er_quarter_anchor VALUES (?,?,?,?,?,?,?)',(
                SYMBOL,Q,origin,origin,start,start+2_000,json.dumps(immutable)))
    inputs=[]
    for i,t in enumerate(range(start,E,M)):
        if mode=='missing' and i==6:
            continue
        receipt=as_of+1 if mode=='late' and i==6 else t+M+5_248
        inputs.append(ClosedBar(t,receipt,101.,102.1+i/10.,96.9,101.,1.,101.))
    bars.record(SYMBOL,M,tuple(inputs))
    if mode in ('on-time-direct','late-direct'):
        got=E+901_467 if mode=='late-direct' else E+12_000
        bars.record(SYMBOL,Q,(ClosedBar(start,got,101.,104.,96.,102.,15.,1500.),))
    image=tuple(bars.db.iterdump())
    actual=ck.original_clock_sample(SYMBOL,Q,proof,E,as_of)
    assert tuple(bars.db.iterdump())==image, 'C11_ATR_CAUSAL_FALLBACK_WROTE_CANONICAL_STATE'
    if mode in ('missing','late','missing-anchor'):
        assert actual is None, 'C11_ATR_CAUSAL_FALLBACK_BACKDATED_OR_FABRICATED'
    else:
        real=(bars.range(SYMBOL,Q,start,E,as_of) if mode=='on-time-direct'
              else project_closed_minutes(bars,SYMBOL,Q,start,E,as_of))[0]
        expected=dict(advance(immutable,real,Q),actual_received_ms=real.received_ms)
        assert actual==expected, ('C11_ATR_ORIGINAL_1M_BASIS_DISCARDED',mode,actual is None)
        assert actual['known'] and actual['source_end_ms']==E
    bars.db.close()


def held_without_wider_close(timely):
    # Live-shaped ACT case: authenticated 15m recurrence stops at the
    # quarter start, the terminal wide row/anchor is absent, and all raw
    # minutes (or one late minute) are present. Independently captured 5m
    # remains the source of the entry/holding recurrence.
    from atr_er_checkpoint import VERSION
    from causal_bars import FIVE
    from native_protection import FeatureSpan
    from c11_primary_decision_seam_v1.rpd5_producer import SegmentStart
    bars=CausalBars(':memory:')
    proof=SegmentStart(SYMBOL,origin,origin)
    bars.set_segment(proof)
    ck=AtrErCheckpoint(bars)
    for width,target in ((FIVE,E),(Q,start)):
        state=new_atr()
        observed=origin
        for t in range(origin,target,width):
            bar=ClosedBar(t,t+width,101.,103.,98.,100.+(t//width)%3,5.,500.)
            result=advance(state,bar,width)
            observed=bar.received_ms
        with bars.db:
            bars.db.execute('INSERT INTO atr_er_checkpoint VALUES (?,?,?,?,?,?,?,?)',
                            (SYMBOL,width,VERSION,origin,origin,observed,target,json.dumps(state)))
            bars.db.execute('INSERT INTO atr_er_sample VALUES (?,?,?,?,?,?,?,?,?)',
                            (SYMBOL,width,target,observed,int(result['known']),
                             result['consecutive_bars'],result['atr'],result['multiplier'],result['signed']))
    minute=tuple(ClosedBar(t,t+M+1 if timely or i!=6 else as_of+1,101.,103.,98.,102.,5.,500.)
                 for i,t in enumerate(range(start,E,M)))
    bars.record(SYMBOL,M,minute)
    pair='SYNTH/USDT:USDT'
    bot=N(exchange=N(markets={pair:{'id':SYMBOL,'info':{'onboardDate':origin}}}))
    import warm_release_binding as owner
    features=FeatureSpan(bars,None)
    # With the released code there is no owner-specific feature binding.
    create=getattr(owner,'bind_held_clock_features',lambda x:x)
    actual=create(features).read_original_clock(bot,pair,E,as_of)
    if timely:
        assert actual and actual['source_at15']==E,'C11_HELD_QUARTER_LOST_DESPITE_COMPLETE_TIMELY_MINUTES'
        assert ck.cursor(SYMBOL,Q,proof)==E
        assert not bars.range(SYMBOL,Q,start,E,as_of),'C11_DERIVATION_OVERWROTE_VENUE_ROWS'
    else:
        assert actual is None and ck.cursor(SYMBOL,Q,proof)==start,'C11_HELD_QUARTER_BACKDATED_SOURCE'
    bars.db.close()

for scenario in ('late-direct','missing','late','missing-anchor','on-time-direct'):
    case(scenario)
held_without_wider_close(True)
held_without_wider_close(False)
print('C11_MATURE_ATR_EXACT_ORIGINAL_1M_PROJECTION_LATE_DIRECT_IGNORED')
