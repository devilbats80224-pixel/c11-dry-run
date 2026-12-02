"""Fallback acquires exact own timestamp gaps; synthetic public replies only."""
from pathlib import Path
import sys
from types import SimpleNamespace as N
from unittest.mock import patch

root=Path(__file__).parent/'source'
sys.path[:0]=[str(root/'c11_owned_modules'),str(root/'c11_worker'),
              str(root/'c11_worker'/'ports'),str(root.parent.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q
from native_candles import NativeCandles
from bridge_protocol import Refused

E=Q*900
sym='SYNTHUSDT'
pair='SYNTH/USDT:USDT'
db=CausalBars(':memory:')
clock=E+2_000
end=E-Q
a,b,c,d=(E-13*M,E-12*M,E-8*M,E-4*M)
missing={a,b,c,d}
held={c}
calls=[]
scenario={'first':True}
db.record(sym,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.,150.,15000.)
                      for t in range(E-260*Q,E,Q)))
db.record(sym,M,tuple(ClosedBar(t,t+M,100.,101.,99.,100.,10.,1000.)
                      for t in range(E-30*M,E,M) if t not in missing))
def response(params):
    assert params['symbol']==sym and params['interval']=='1m'
    times=tuple(range(params['startTime'],params['endTime']+1,M))
    calls.append(times)
    assert not any(t in held for t in times), 'C11_FALLBACK_REQUEST_OVERLAPPED_PENDING'
    assert params['limit']==len(times)
    # A genuine short response contains only the first minute of this gap.
    rows=(times[0],) if scenario['first'] and times==(a,b) else times
    return [[t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0'] for t in rows]

fact=N(symbol=sym,pair=pair,expires_ns=500_000_000)
market=dict(id=sym,symbol=pair,active=True,swap=True,linear=True,settle='USDT',quote='USDT')
lane=N(covers_native_public=lambda *_:False,
       covers_native_minute_interval=lambda name,lo,hi:name==sym and any(t in held for t in range(lo,hi,M)))
bot=N(exchange=N(markets={pair:market},_api=N(fapiPublicGetKlines=response)),
      feed=N(latest_owner_observation=(fact,)),observed_ranked=lambda row: row is fact,
      _c11_owned_data_lane=lane)
candles=NativeCandles(db)
def tick():
    try:
        candles.update_nw(bot,pair,sym,E)
        return True
    except Refused:
        return False
with patch('native_candles.time.time_ns',return_value=clock*1_000_000), \
     patch('native_candles.time.monotonic_ns',return_value=1_000):
    assert not tick()
    assert calls==[(a,b),(d,)], ('C11_WARM_SPARSE_INITIAL_RANGE', calls)
    assert db.range(sym,M,a,a+M,clock)
    scenario['first']=False
    assert not tick()
    assert calls[-1]==(b,) and len(calls)==3, ('C11_WARM_SPARSE_REMAINDER_NOT_REPLANNED',calls)
    held.clear()
    db.record(sym,M,(ClosedBar(c,clock,100.,101.,99.,100.,10.,1000.),))
    assert tick() and tick()
    assert len(calls)==3
print('C11_WARM_EXACT_GAPS_AFTER_SHORT_REPLANNED_WITHOUT_DUPLICATE')

# Native original task has an independent contiguous-receipt ABI. Prove the
# smallest safe contiguous horizon using the actual closed-quarter and known
# preceding 5m inputs. This is not a change to managed-position exit context.
from native_minute_projection import project
from previous_five_from_minute import PreviousFivePlan, fill_previous_five
from warm_release_binding import WarmReleaseBinding
from coordinator import Scope
from dynamic_minute_span import select_minute_span
from causal_bars import FIVE
from native_minute_clock import admitted_closed_clock

archive=db.range(sym,Q,E-260*Q,E-Q,clock)
scope=Scope(pair,sym,7,E,E+50_000)
binding=WarmReleaseBinding.__new__(WarmReleaseBinding)
binding.prefix={scope:((),archive)}
def raw(count):
    return tuple((t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0')
                 for t in range(E-count*M,E,M))
counts={}
for previous_gaps,expected in (((),15),((E-20*M,),20),((E-25*M,),25),
                               ((E-55*M,E-20*M),55),((E-170*M,E-90*M),170)):
    keys=range(min(previous_gaps,default=E-Q),E-Q,FIVE)
    known=tuple((t,None if t in previous_gaps else ClosedBar(t,t+FIVE,100.,101.,99.,100.,50.,5000.))
                for t in keys)
    if previous_gaps:
        binding.prefix[scope]=PreviousFivePlan(E,known,archive)
    planned=binding.minute_span(scope)
    want=tuple(ClosedBar(t,clock,100.,101.,99.,100.,50.,5000.) if bar is None else bar for t,bar in known)
    baseline=project(E,raw(max(30,expected)),clock,clock,want,archive)
    assert baseline is not None
    recovered=fill_previous_five(binding.prefix[scope],E,raw(expected),clock) if previous_gaps else ((),archive)
    if previous_gaps:
        old_receipt=raw(max(30,expected))
        assert fill_previous_five(binding.prefix[scope],E,old_receipt,clock)==(want,archive), (
            'C11_TIMELY_WIDER_RECEIPT_WAS_NOT_REUSED', expected, len(old_receipt))
        assert fill_previous_five(binding.prefix[scope],E,old_receipt[:2]+old_receipt[3:],clock) is None
    assert admitted_closed_clock(E,scope.expires,E+10,clock,clock,raw(expected))
    assert not admitted_closed_clock(E,scope.expires,E+10,clock,clock-1,raw(expected))
    assert not admitted_closed_clock(E,scope.expires,E+10,clock,scope.expires,raw(expected))
    assert recovered==(want,archive), ('C11_MINIMAL_WARM_SPAN_CANNOT_RECOVER_IDENTICAL_PREVIOUS_FIVE',expected)
    actual=project(E,raw(expected),clock,clock,*recovered)
    assert actual is not None and actual[1:]==baseline[1:]
    assert db.recent_primary(sym,E,clock,scoped_quarters=actual[2][1],scoped_minutes=actual[0][1][-15:])==(
        db.recent_primary(sym,E,clock,scoped_quarters=baseline[2][1],scoped_minutes=baseline[0][1][-15:]))
    assert planned==expected, ('C11_INHERITED_WARM_FETCH_EXCEEDS_ORIGINAL_REQUIRED_SPAN',expected,planned)
    counts[previous_gaps]=planned
assert select_minute_span(E,((E-21*M,None),)) is None
print('C11_ORIGINAL_WARM_TAIL_NOT_OVERSIZED_VARIABLE_SPANS',list(counts.values()))
