"""Closed direct 15m must not substitute for actual final ten minutes."""
import sys
from pathlib import Path
from types import SimpleNamespace as N
p=Path(__file__).parent
sys.path[:0]=[str(p/'source/c11_owned_modules'),str(p/'source/c11_worker'),
              str(p/'source/c11_worker/ports'),str(p.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,QUARTER as Q,MINUTE as M
from c11_nw15_primary_signal_port_v1.primary15 import IndependentBackupCandle15
from direct_quarter_lane import DirectQuarterLane
from shared_history_forwarder import SharedHistoryForwarder
from shared_native_budget import SharedNativeBudget
E=900*Q
sym='SYNTHUSDT'
now=[E+20]
wall=lambda:now[0]
db=CausalBars(':memory:')
start=E-260*Q
from math import sin
prefix=((t,100+15*sin(i/4)+i/100) for i,t in enumerate(range(start,E-Q,Q)))
db.record(sym,Q,tuple(ClosedBar(t,t+Q,x,x+2,x-2,x,150.,15000.) for t,x in prefix))
terminal=ClosedBar(E-Q,E+90,101.,103.,99.,101.,150.,15000.)
minutes=tuple(ClosedBar(t,t+M+1,100.,102.,98.,100.,10.,1000.) for t in range(E-10*M,E,M))
db.record(sym,M,minutes)
c=N(symbol=sym,pair='SYNTH/USDT:USDT',generation=7,expires_ns=500_000_000)
bot=N(feed=N(latest_owner_observation=(c,)),observed_ranked=lambda r:r is c,
      _owned_original_cycle_deadline_ns=400_000_000,
      policy=N(candles=N(market=lambda *_:None)))
budget=SharedNativeBudget(wall)
budget.set_scope(c.generation,E)
forward=SharedHistoryForwarder(budget,wall,start=lambda:None)
forward.pump=lambda:None
lane=DirectQuarterLane(forward,db,wall,lambda:10_000_000,lambda *_:False)
scope=N(symbol=sym,pair=c.pair,generation=7,end=E,expires=E+5000)
assert lane.validated_terminal_inputs(bot,c,scope)==('DIRECT_15M_RECEIPT_UNAVAILABLE',None)
lane.cycle(bot,(c,),{(c.pair,sym,E):start})
tag,(_,job,token,*_)=next(iter(forward.waiting.items()))
assert (job.start,job.stop)==(E-Q,E) and job.n==1
forward.inbound(dict(ready=tag,abi=3))
assert budget.already_sent(token)
now[0]=E+90
forward.inbound(dict(tag=tag,status=200,used=7,wire_ms=E+22,received=now[0],
                     rows=[[E-Q,'101','103','99','101','150',E-1,'15000',1,'0','0','0']]))
lane.cycle(bot,(c,),{})
assert db.range(sym,Q,E-Q,E,wall())==(terminal,)
status,ready=lane.validated_terminal_inputs(bot,c,scope)
assert status=='DIRECT_15M_WITH_AUTHENTIC_FINAL_TEN' and ready is not None,(status,ready)
bars,raw,signal=ready
assert isinstance(bars[-1],IndependentBackupCandle15) and bars[-1].close==101 and raw==minutes
assert signal.status in ('NO_SIGNAL','NW15_PRIMARY_SIGNAL'),signal
db.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms=?',(sym,M,E-5*M))
assert lane.validated_terminal_inputs(bot,c,scope)==('MINUTE_SERIES_INCOMPLETE',None)
bot.feed.latest_owner_observation=()
assert lane.validated_terminal_inputs(bot,c,scope)==('DIRECT_15M_RECEIPT_UNAVAILABLE',None)
print('C11_AUTHENTIC_DIRECT_TERMINAL_NEEDS_GENUINE_FINAL_TEN')
