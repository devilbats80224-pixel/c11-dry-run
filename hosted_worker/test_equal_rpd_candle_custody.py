"""An earlier authenticated receipt matches later durable canonical candles exactly."""
from types import SimpleNamespace as N
from pandas import DataFrame,to_datetime
from causal_bars import CausalBars,ClosedBar,MINUTE,FIVE,QUARTER
from coordinator import Scope,Receipt
from native_entry_owner import NativeEntryOwner
from primary_only_route import PrimaryMinuteJob
from typed_terminal_receipt import received_terminal
from unified_owner import UnifiedScheduler
from warm_release_binding import WarmReleaseBinding

E=1795824900000
sym='FIXTUREUSDT'
pair='FIXTURE/USDT:USDT'
generation=11809
s=Scope(pair,sym,generation,E,E+46_500)
now=[E+11_800]
store=CausalBars(':memory:')
origin=E-402*QUARTER
terminal=E-QUARTER
def candles(a,b,width,v):
    return tuple(ClosedBar(t,t+width,1.,1.01,.99,px,v,v) for t in range(a,b,width)
                 for px in (1.+((t-origin)//QUARTER%13-6)*.001 if t<terminal else 1.,))
prefix5=candles(origin,terminal,FIVE,5.)
prefix15=candles(origin,terminal,QUARTER,15.)
minutes=candles(terminal,E,MINUTE,1.)
fives=candles(terminal,E,FIVE,5.)
quarter=candles(terminal,E,QUARTER,15.)
job=PrimaryMinuteJob(sym,generation,E,s.expires,terminal,E,'a'*32)
bucket=lambda rows:tuple((r.open_ms,str(r.op),str(r.high),str(r.low),str(r.close),str(r.volume),
                      r.open_ms+MINUTE-1,str(r.quote),0,'0','0','0') for r in rows)
token=N(ticket=job.ticket)
tape=bucket(minutes)
typed=received_terminal(job,token,dict(status=200,wire_ms=E+2700,received=E+2900,
    rows=list(map(list,tape))),E+2650,now[0],lambda p:p is token)
qrows=prefix15[-259:]+quarter
def material_frame(bars):
    return DataFrame([(to_datetime(b.open_ms,unit='ms',utc=True),*b.payload()[:5]) for b in bars],
                       columns=('date','open','high','low','close','volume'))
frame=material_frame(qrows)
ready=N(store=store,effective_expiry=lambda scope,_:scope.expires,
        authority=lambda scope,_:scope is s,latency_budget=1)
candidate=N(pair=pair,symbol=sym,generation=generation)
bot=N(config={'dry_run':True},_owned_revisit_reconciled=True,
      _owned_revisit_protection_completed=True,native_paper_exchange=lambda:True)
sc=object.__new__(UnifiedScheduler)
from threading import get_ident
sc.thread=get_ident()
sc.closed=False
sc.wall=lambda:now[0]
sc.marker=(generation,E)
sc.covers={}
sc.first_gate=None
sc.commit_and_decide=N(remaining=lambda:100, wants_multilane=lambda *_:False)
sc.plan=N(current=lambda scope,_now:scope is s and _now<s.expires,
          accepted_candidate=lambda scope:candidate if scope is s else None,
          last={})
sc.worker=N(freqtrade=bot)
sc.adapter=N(ready=ready,_proven={})
sc.diagnostic=None
sc.typed_warm_terminal=lambda scope,t:typed if scope is s and typed.matches(job,s,t) else None
sc.typed_warm_planned_scope=lambda p,e:s
sc.warm=WarmReleaseBinding(sc)
sc.warm.selected.add(s)
sc.warm.prefix[s]=(prefix5[-3:],prefix15[-259:])
store.record(sym,QUARTER,prefix15)
owner=NativeEntryOwner(trusted_owner_input=sc.consume_ready_only,record=lambda *_:None,
    provisional=lambda *_:s,revisit_ready=sc.revisit_ready,
    revisit_frame=sc.original_revisit_frame,revisit_frame_current=sc.revisit_frame_current,
    discard_revisit_frame=sc.discard_revisit_frame,
    requires_staged_revisit_frame=sc.requires_staged_revisit_frame)
owner.holds[pair]=s
from dataclasses import replace
from c11_primary_decision_seam_v1.rpd5_producer import SegmentStart
store.set_segment(SegmentStart(sym,origin,origin))
store.record(sym,FIVE,prefix5)
for width,rows in ((MINUTE,minutes),(FIVE,fives),(QUARTER,quarter)):
    store.record(sym,width,tuple(replace(r,received_ms=E+3500) for r in rows))
for _ in range(4): store.rpd_progress(sym,E,E+7200)
assert store.rpd_sample(sym,E,now[0]).known
from warm_release_binding import _durable_terminal_matches
m=replace(minutes[-1],received_ms=E+2900)
values=m.payload()
assert not _durable_terminal_matches((E+3500,*values),m,MINUTE,E+3499)
assert not _durable_terminal_matches((E+3500,*values[:-1],2.),m,MINUTE,E+7200)
saved_before=store.db.execute('SELECT * FROM candle ORDER BY width,open_ms').fetchall()
calls=[]
strategy=N(timeframe='15m',config={'dry_run':True,'candle_type_def':'futures'},
    dp=N(ohlcv=lambda *_,**__:frame),primary_inputs=lambda *_:'native')
def original(df,_):
    if hasattr(bot,'_c11_native_primary_handoff'):
        assert bot._c11_native_primary_handoff.resolve(pair,candidate,E) is not None
        calls.append('strategy')
    return df
assert owner.one_public_revisit(strategy,pair), 'C11_FIXTURE_TYPED_ADOPTION_FAILED'
staged=owner.take_revisit_frame(frame,{'pair':pair})
assert staged is not None
owner.advise(strategy,original,staged,{'pair':pair})
owner.reset_revisit_frame()
assert store.db.execute('SELECT * FROM candle ORDER BY width,open_ms').fetchall()==saved_before
assert calls==['strategy'], 'C11_EXACT_EQUAL_LATER_DURABLE_CANDLE_SUPPRESSES_READY_RPD'
assert not owner.one_public_revisit(strategy,pair)
print('C11_EXACT_LATER_DURABLE_CANDLE_REUSED_ONCE')
