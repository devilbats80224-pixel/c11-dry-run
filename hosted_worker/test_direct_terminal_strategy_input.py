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
c=N(symbol=sym,pair='SYNTH/USDT:USDT',generation=7,rank=1,ratio=23,received_at='committed-page',expires_ns=500_000_000)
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
# Drive the existing owner's publish/once-only gate with real durable
# five-minute recurrence and the original strategy seam (no mock decision).
from causal_bars import FIVE,SegmentStart
from coordinator import Scope as NativeScope
from warm_release_binding import WarmReleaseBinding
from committed_projection import FRAME_COLUMNS
from c11_primary_decision_seam_v1.primary_seam import BoundOI,MinuteInput,Scope,decide
from c11_primary_decision_seam_v1.exact_rpd5_join import join
from c11_closed5_rejected_break_port_v1.rejected_break import ClosedMinute
from pandas import DataFrame,to_datetime
from decimal import Decimal
origin=E-300*FIVE
db.set_segment(SegmentStart(sym,origin,origin))
series=((t,110+20*sin(i/7)+i/20) for i,t in enumerate(range(origin,E,FIVE)))
db.record(sym,FIVE,tuple(ClosedBar(t,t+FIVE,v,v+2,v-2,v,50.,5000.) for t,v in series))
rp=db.rpd_progress(sym,E,wall())
assert rp is not None and rp.closed().known, 'C11_TEST_ORIGINAL_RPD_NOT_READY'
bot.config={'dry_run':True}
bot.native_paper_exchange=lambda:True
bot._owned_revisit_no_positions=True
bot._owned_revisit_reconciled=True
sc=N(worker=N(freqtrade=bot),wall=wall,marker=(c.generation,E),
     isolated_history=N(direct_quarter=lane),
     adapter=N(ready=N(store=db,effective_expiry=lambda s,_:s.expires,authority=lambda *_:True,latency_budget=30)),
     plan=N(current=lambda *_:True,accepted_candidate=lambda s:c),
     commit_and_decide=N(remaining=lambda:1000))
scope=NativeScope(c.pair,c.symbol,c.generation,E,E+400)
warm=WarmReleaseBinding(sc)
warm.selected.add(scope)
assert warm.prepare_direct(scope,scope), 'C11_DIRECT_BACKUP_CANNOT_ARM_ORIGINAL_PUBLISHER'
original=warm.frame(scope)
frame=DataFrame(((x.open_ms,x.op,x.high,x.low,x.close,x.volume) for x in original),columns=FRAME_COLUMNS)
frame['date']=to_datetime(frame['date'],unit='ms',utc=True)
seen=[]
def original_strategy():
    material,closed=bot._c11_native_primary_handoff.resolve(c.pair,c,E)
    boundary=Scope(sym,E)
    _,rpd=join(boundary,wall(),[closed])
    ci=[MinuteInput(sym,x.received_ms,ClosedMinute(x.open_ms+M,x.high,x.low,x.close))
        for x in material[1]]
    decision=decide(boundary,as_of_ms=wall(),valid_until_ms=scope.expires,candle_symbol=sym,
                    candles15=material[0],minutes=ci,oi=BoundOI(boundary,Decimal('23'),E,E+400),rpd=rpd)
    seen.append(decision)
    return decision
label,decision=warm.publish(scope,lambda:frame,original_strategy)
assert (label, len(seen))==('ORIGINAL_NATIVE_CALLBACK',1),(label,seen)
assert decision.state in ('NO_SIGNAL','PRIMARY_SIGNAL_ONLY','VETO','BLOCKED'),decision
assert warm.publish(scope,lambda:frame,original_strategy)[0]=='HOLD_ALREADY_DRAINED' and len(seen)==1
assert not forward.waiting and not warm.readable
# Exact refreshed pub is accepted without permitting any newer/different
# origin or treating its lease as an extension of this receipt.
current=N(**vars(c))
bot.observed_ranked=lambda r:r is current
bot.feed.latest_owner_observation=(current,)
assert lane.validated_terminal_inputs(bot,current,scope)[0]=='DIRECT_15M_WITH_AUTHENTIC_FINAL_TEN'
c=current

db.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms=?',(sym,M,E-5*M))
assert lane.validated_terminal_inputs(bot,c,scope)==('MINUTE_SERIES_INCOMPLETE',None)
bot.feed.latest_owner_observation=()
assert lane.validated_terminal_inputs(bot,c,scope)==('DIRECT_15M_RECEIPT_UNAVAILABLE',None)
print('C11_AUTHENTIC_DIRECT_TERMINAL_NEEDS_GENUINE_FINAL_TEN')
