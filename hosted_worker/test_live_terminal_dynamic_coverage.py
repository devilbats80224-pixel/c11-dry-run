"""A live terminal minute is a time interval, not a hardcoded request width."""
from pathlib import Path
import sys
from types import SimpleNamespace as N
from unittest.mock import patch
from threading import get_ident

root=Path(__file__).parent/'source'
sys.path[:0]=[str(root/'c11_owned_modules'),str(root/'c11_worker'),
              str(root/'c11_worker'/'ports'),str(root.parent.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,MINUTE as M
from coordinator import Scope
from native_candles import NativeCandles
from unified_owner import UnifiedScheduler
from owner_wrapper import OwnedWrapper

E=32_400_000
now=E+5_000
sym='FIXTUREUSDT'
pair='FIXTURE/USDT:USDT'
other=Scope('OTHER/USDT:USDT','OTHERUSDT',1,E,E+60_000)
scope=Scope(pair,sym,1,E,E+60_000)
s=object.__new__(UnifiedScheduler)
s.thread=get_ident()
s.closed=False
s.marker=(1,E)
s.wall=lambda:now
s.adapter=N(ready=N(authority=lambda scope,at: at<scope.expires))
s.queue=N(pending_or_proven=lambda token:token=='queued')
s.verified=set()
s.plan=N()
lane=object.__new__(OwnedWrapper)
lane.owner=get_ident()
lane.yielded=True
lane.scheduler=s
cand=N(pair=pair,symbol=sym,expires_ns=(now+10_000)*1_000_000)
market=dict(id=sym,symbol=pair,active=True,swap=True,linear=True,settle='USDT',quote='USDT')
bot=N(exchange=N(markets={pair:market}),_c11_owned_data_lane=lane)

for span in (*range(15,65,5),155,495):
    db=CausalBars(':memory:')
    c=NativeCandles(db)
    calls=[]
    def query(_bot,symbol,width,start,end,count,**_):
        calls.append((symbol,width,start,end,count))
        db.record(symbol,width,(ClosedBar(start,now,100.,101.,99.,100.,10.,1000.),))
    c.query=query
    key=(sym,M,E-span*M,E,span)
    before=(sym,M,E-(span+1)*M,E-M,span)
    foreign=(other.symbol,M,E-span*M,E,span)
    with patch('native_candles.time.time_ns',return_value=now*1_000_000):
        s.covers={key:scope}
        s.tickets={key:'queued'}
        c.refill_due_terminal_minute(bot,cand,E)
        assert not calls, ('C11_DOUBLE_TERMINAL_WIRE_FOR_DYNAMIC_OWNER_RANGE',span,calls)
        s.covers={before:scope,foreign:other,key:scope}
        s.tickets={before:'queued',foreign:'queued',key:'retired'}
        c.refill_due_terminal_minute(bot,cand,E)
        c.refill_due_terminal_minute(bot,cand,E)
        assert calls==[(sym,M,E-M,E,1)], ('C11_EXACT_TERMINAL_FALLBACK_NOT_ONCE',span,calls)
    db.db.close()
print('C11_TERMINAL_COVERAGE_RESOLVES_ACTUAL_TIME_INTERVAL')
