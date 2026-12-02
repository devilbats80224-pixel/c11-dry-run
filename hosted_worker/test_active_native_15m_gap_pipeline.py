"""Exercise the installed worker's active market hook and post-protection fallback."""
from pathlib import Path
from types import SimpleNamespace as N,ModuleType
from unittest.mock import patch
import sys
p=Path(__file__).parent
sys.path[:0]=[str(p/'source/c11_owned_modules'),str(p/'source/c11_worker'),
              str(p/'source/c11_worker/ports'),str(p.parent/'native_ccxt_projection')]
# The packaged image has real CandleType and StandalonePolicy. Local
# source-only probes have no Freqtrade installed and use the same sentinel.
try:
    from freqtrade.enums import CandleType
except ModuleNotFoundError:
    enums=ModuleType('freqtrade.enums')
    enums.CandleType=CandleType=N(FUTURES='futures')
    sys.modules['freqtrade.enums']=enums
    policy=ModuleType('standalone_policy')
    policy.INPUT_ERRORS=(ValueError,TypeError)
    sys.modules['standalone_policy']=policy
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q
from native_candles import NativeCandles
from native_refresh_cycle import flat_native_refresh
from feature_warmup import FeatureWarmup
E=Q*900
start=E-20*Q
sym='SYNTHUSDT'
pair='SYNTH/USDT:USDT'
lo,busy,hi=E-17*Q,E-8*Q,E-6*Q
misses={lo,busy,hi}
candidate=N(pair=pair,symbol=sym,expires_ns=900_000_000)
opened=E+4000
wall=[opened]
db=CausalBars(':memory:')
db.record(sym,Q,tuple(ClosedBar(t,t+Q,100.,104.,99.,100.,150.,15000.)
                      for t in range(start,E,Q) if t not in misses))
db.record(sym,M,tuple(ClosedBar(t,t+M,100.,104.,99.,100.,10.,1000.)
                      for t in range(E-Q,E,M)))
market=dict(id=sym,symbol=pair,active=True,swap=True,linear=True,settle='USDT',quote='USDT')
owner=N(covers_native_public=lambda *_:False,
        covers_native_interval=lambda symbol,width,a,b:(symbol,width,a,b)==(sym,Q,busy,busy+Q))
pre=[];wires=[];withheld={hi}
def broad(keys,**kw):
    pre.append((keys,kw.get('since_ms')))
    return {}
def endpoint(params):
    assert (params['symbol'],params['interval'])==(sym,'15m')
    t=params['startTime']
    assert params['limit']==1 and t in (lo,hi) and params['endTime']==t+Q-1
    wires.append(t)
    return [] if t in withheld else [[t,'100','104','99','100','150',t+Q-1,'15000',1,'0','0','0']]
exchange=N(refresh_latest_ohlcv=broad,markets={pair:market},_klines={},
           _api=N(fapiPublicGetKlines=endpoint))
bot=N(exchange=exchange,config={'dry_run':True},policy=N(bars=db,candles=NativeCandles(db)),
      _owned_revisit_no_positions=True,_owned_revisit_reconciled=True,
      _owned_original_cycle_deadline_ns=800_000_000,_c11_owned_data_lane=owner,
      feed=N(latest_owner_observation=(candidate,)),observed_ranked=lambda row:row is candidate)
key=(pair,'15m',CandleType.FUTURES)
method=FeatureWarmup()
def refresh():
    with flat_native_refresh(bot) as due:
        frame=exchange.refresh_latest_ohlcv([key],since_ms=start)
        return due,frame
with patch('native_refresh_cycle.time.time_ns',side_effect=lambda:wall[0]*1_000_000), \
     patch('feature_warmup.time.time_ns',side_effect=lambda:wall[0]*1_000_000), \
     patch('native_candles.time.time_ns',side_effect=lambda:wall[0]*1_000_000), \
     patch('feature_warmup.time.monotonic_ns',return_value=1000), \
     patch('native_candles.time.monotonic_ns',return_value=1000):
    due,frames=refresh()
    assert not pre, ('C11_ACTIVE_NATIVE_REFRESH_ISSUED_UNSCOPED_WIDE_BACKUP',len(pre))
    assert key not in frames
    terminal,backup=due
    assert backup=={(pair,sym,E):start} and not terminal
    scheduled=[]
    owner.reconcile_direct_quarters=lambda _bot,rows,due:scheduled.append((rows,due))
    method.after_protection(bot,verified_cycle_rows=(candidate,),due_terminal=terminal,due_backup=backup)
    assert scheduled==[((candidate,),backup)] and not wires
    # Only the data owner may persist these real 15m receipts; independent
    # relay/short retry is exercised in test_async_exact_quarter.py.
    db.record(sym,Q,tuple(ClosedBar(t,wall[0],100.,104.,99.,100.,150.,15000.) for t in (lo,hi)))
    db.record(sym,Q,(ClosedBar(busy,wall[0],100.,104.,99.,100.,150.,15000.),))
    due,frames=refresh()
    assert key in frames and len(frames[key])==20 and not any(due)
    assert bot._c11_trial_native_frame_sources[key]=='direct_15m_fallback'
    assert not db.range(sym,M,lo,lo+Q,wall[0]), 'C11_ACTIVE_FALLBACK_FABRICATED_MINUTES'
    assert not wires and not pre
    # A strictly authenticated original 15m ticket already holds the
    # missing quarter, but it has not committed to the canonical store.
    db.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms=?',(sym,Q,busy))
    db.db.commit()
    owned_quarter=ClosedBar(busy,wall[0],100.,104.,99.,101.,150.,15000.)
    owner.verified_native_quarters=lambda p,s,a,b,t:((owned_quarter,)
        if (p,s,a,b,t)==(pair,sym,start,E,wall[0]) else ())
    due,frames=refresh()
    assert key in frames and len(frames[key])==20 and not any(due), 'C11_AUTHENTIC_OWNED_15M_NOT_VISIBLE_TO_ANALYZER'
    assert not db.range(sym,Q,busy,busy+Q,wall[0]) and not wires and not pre
    # An accepted original minute ticket can be visible to the analyzer
    # before the unchanged atomic canonical commit; no keeper may insert it here.
    db.record(sym,Q,(owned_quarter,))
    db.db.execute('DELETE FROM candle WHERE symbol=? AND ((width=? AND open_ms>=?) OR (width=? AND open_ms=?))',
                  (sym,M,E-Q,Q,E-Q))
    db.db.commit()
    closed_minutes=tuple(ClosedBar(t,wall[0],100.,104.,99.,102.,10.,1000.) for t in range(E-Q,E,M))
    owner.verified_native_minutes=lambda p,s,a,b,t:(closed_minutes if (p,s,a,b,t)==(pair,sym,start,E,wall[0]) else ())
    due,frames=refresh()
    assert key in frames and len(frames[key])==20 and not any(due), 'C11_AUTHENTIC_OWNED_1M_NOT_VISIBLE_TO_ANALYZER'
    assert frames[key].iloc[-1]['close']==102 and not db.range(sym,M,E-Q,E,wall[0])
    assert not wires and not pre
print('C11_ACTIVE_NATIVE_REFRESH_EXACT_GAPS_AFTER_PROTECTION_AND_CANONICAL_FRAME')

# A genuine held peer keeps its original protective DP market call. An
# independently ranked flat candidate must not get a synchronous broad 15m
# fetch merely because an unrelated peer is held.
held='HELD/USDT:USDT'
held_req=(held,'15m',CandleType.FUTURES)
bot._owned_revisit_no_positions=False
bot._owned_protection_pairs=frozenset((held,))
with patch('native_refresh_cycle.time.time_ns',side_effect=lambda:wall[0]*1_000_000), \
     patch('native_refresh_cycle.time.monotonic_ns',return_value=1000):
    with flat_native_refresh(bot) as due:
        frames=exchange.refresh_latest_ohlcv([held_req,key],since_ms=start)
    assert pre==[([held_req],start)], ('C11_MANAGED_REFRESH_SENT_UNOWNED_CANDIDATE_15M',pre)
    assert key in frames and not any(due)
    pre.clear()
    # Unknown positions cannot be classified from a prior cycle or from
    # the last runtime's whitelist; leave original protection data intact.
    bot._owned_protection_pairs=None
    with flat_native_refresh(bot):
        exchange.refresh_latest_ohlcv([held_req,key],since_ms=start)
    assert pre==[([held_req,key],start)], 'C11_MANAGED_UNKNOWN_POSITIONS_CHANGED_NATIVE_REFRESH'
print('C11_MANAGED_CANDIDATE_INPUT_DOES_NOT_OVERRIDE_HELD_PROTECTION')

# The original scheduler's owner proof allows a read, not a new authority.
from coordinator import Scope,Ticket,Receipt
from unified_owner import UnifiedScheduler
from threading import get_ident
reader=UnifiedScheduler.__new__(UnifiedScheduler)
reader.thread=get_ident();reader.closed=False
reader.wall=lambda:wall[0]
s=Scope(pair,sym,7,E,E+8_000)
ticket=Ticket('test-native-15m',s,'15m',E+100,20)
raw=tuple((at,'100','104','99','101','150',at+Q-1,'15000',10,'0','0','0')
          for at in range(start,E,Q))
k=(sym,Q,start,E,20)
reader.marker=(7,E)
reader.covers={k:s};reader.tickets={k:ticket.request_id};reader.verified={k}
good=Receipt(ticket,E+1200,raw,'a'*64)
reader.adapter=N(_proven={ticket.request_id:good},ready=N(authority=lambda scope,_:scope is s))
assert reader.verified_native_quarters(pair,sym,start,E,wall[0])[-1].close==101
assert not reader.verified_native_quarters(pair,sym,start,E,E+1000)
assert not reader.verified_native_quarters('WRONG',sym,start,E,wall[0])
assert not reader.verified_native_quarters(pair,'WRONG',start,E,wall[0])
reader.marker=(8,E)
assert not reader.verified_native_quarters(pair,sym,start,E,wall[0])
reader.marker=(7,E)
reader.adapter._proven[ticket.request_id]=Receipt(ticket,good.received_ms,raw[:-1],good.source_proof)
assert not reader.verified_native_quarters(pair,sym,start,E,wall[0])
reader.adapter._proven[ticket.request_id]=good
wall[0]=s.expires
assert not reader.verified_native_quarters(pair,sym,start,E,wall[0])
print('C11_OWNER_AUTHENTIC_15M_ANALYSIS_WITHOUT_NEW_WIRE_OR_COMMIT')

# Same original receipt all the way through the installed scheduler's read
# boundary, with an exact full shape, current authority and as-of controls.
wall[0]=E+4000
minute_start=E-2*Q
minute_count=(E-minute_start)//M
mt=Ticket('test-native-1m',s,'1m',E+100,minute_count)
mk=(sym,M,minute_start,E,minute_count)
mraw=tuple((at,'100','104','99','102','10',at+M-1,'1000',10,'0','0','0')
           for at in range(minute_start,E,M))
native_minute=[Receipt(mt,E+1200,mraw,'b'*64)]
reader.covers={mk:s};reader.tickets={mk:mt.request_id};reader.verified={mk}
reader.adapter.verified_owned_minute=lambda sc,tid:(native_minute[0]
    if sc is s and tid==mt.request_id else None)
def load_minutes(observed=None):
    return reader.verified_native_minutes(pair,sym,start,E,wall[0] if observed is None else observed)
assert tuple(x.open_ms for x in load_minutes())==tuple(range(minute_start,E,M))
assert not load_minutes(E+900), 'C11_ANALYZER_MINUTES_VISIBLE_BEFORE_OWNER_RECEIPT'
assert not reader.verified_native_minutes('WRONG',sym,start,E,wall[0])
assert not reader.verified_native_minutes(pair,'WRONG',start,E,wall[0])
reader.marker=(8,E)
assert not load_minutes()
reader.marker=(7,E)
native_minute[0]=Receipt(mt,E+1200,mraw[:-1],'b'*64)
assert not load_minutes()
native_minute[0]=Receipt(mt,E+1200,mraw,'b'*64)
wall[0]=s.expires
assert not load_minutes()
print('C11_OWNER_AUTHENTIC_1M_ANALYSIS_WITHOUT_NEW_WIRE_OR_COMMIT')
