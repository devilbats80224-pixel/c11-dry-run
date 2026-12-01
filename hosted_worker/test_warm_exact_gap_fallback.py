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
