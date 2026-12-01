"""Independent 15m only repairs the confirmed 1m-unavailable exact gaps."""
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
wall=E+4000
start=E-260*Q
symbol='BACKUPUSDT'
pair='BACKUP/USDT:USDT'
loc,need_a,held,need_b=E-180*Q,E-66*Q,E-48*Q,E-23*Q
holes={loc,need_a,held,need_b}
db=CausalBars(':memory:')
db.record(symbol,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.,150.,15000.)
                         for t in range(start,E,Q) if t not in holes))
db.record(symbol,M,tuple(ClosedBar(t,t+M,100.,101.,99.,100.,10.,1000.)
                         for a in (loc,E-Q) for t in range(a,a+Q,M)))
calls=[]
busy={held}
withheld={need_b}
def response(params):
    assert (params['symbol'],params['interval'])==(symbol,'15m')
    times=list(range(params['startTime'],params['endTime']+1,Q))
    calls.extend(times)
    assert all(t in holes and t!=loc and t not in busy for t in times), (
        'C11_15M_BACKUP_REFETCHED_KNOWN_OR_OWNED',len(times))
    return [[t,'100','101','99','100','150',t+Q-1,'15000',1,'0','0','0']
            for t in times if t not in withheld]
candidate=N(pair=pair,symbol=symbol,expires_ns=50_000_000)
market=dict(id=symbol,symbol=pair,active=True,swap=True,linear=True,settle='USDT',quote='USDT')
old=N(covers_native_public=lambda *_:False,
      covers_native_interval=lambda s,w,a,b:s==symbol and w==Q and a in busy and b==a+Q)
bot=N(exchange=N(markets={pair:market},_api=N(fapiPublicGetKlines=response)),
      feed=N(latest_owner_observation=(candidate,)),observed_ranked=lambda c:c is candidate,_c11_owned_data_lane=old)
candles=NativeCandles(db)
def try_update():
    try:
        candles.update_nw(bot,pair,symbol,E)
        return True
    except Refused:
        return False
with patch('native_candles.time.time_ns',return_value=wall*1_000_000), \
     patch('native_candles.time.monotonic_ns',return_value=1_000):
    assert not try_update()
    assert calls==[need_a,need_b] and db.range(symbol,Q,loc,loc+Q,wall)
    withheld.clear()
    assert not try_update() and calls==[need_a,need_b,need_b]
    busy.clear()
    db.record(symbol,Q,(ClosedBar(held,wall,100.,101.,99.,100.,150.,15000.),))
    assert try_update() and try_update() and len(calls)==3
print('C11_15M_BACKUP_REUSES_1M_AND_EXISTING_15M_AND_RETRIES_ONLY_ACTUAL_GAP')

# When 1m actually cannot produce a terminal quarter and nothing current
# owns the remaining minute, a real direct 15m backs up that quarter.
db2=CausalBars(':memory:')
candles=NativeCandles(db2)
db2.record(symbol,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.,150.,15000.)
                          for t in range(start,E-Q,Q)))
db2.record(symbol,M,tuple(ClosedBar(t,t+M,100.,101.,99.,100.,10.,1000.)
                          for t in range(E-Q,E-M,M)))
calls=[]
def endpoint(params):
    calls.append((params['interval'],params['startTime'],params['limit']))
    if params['interval']=='1m':
        return []
    t=E-Q
    return [[t,'100','101','99','100','150',E-1,'15000',1,'0','0','0']]
bot.exchange._api.fapiPublicGetKlines=endpoint
with patch('native_candles.time.time_ns',return_value=wall*1_000_000), \
     patch('native_candles.time.monotonic_ns',return_value=1_000):
    assert not try_update()
    assert calls==[('1m',E-M,1),('15m',E-Q,1)], ('C11_DIRECT_BACKUP_NOT_USED_WITH_NO_BASIS',calls)
    assert db2.range(symbol,Q,E-Q,E,wall) and not db2.range(symbol,M,E-M,E,wall)
print('C11_DIRECT_TERMINAL_BACKUP_RECORDED_WITHOUT_FAKE_1M')
