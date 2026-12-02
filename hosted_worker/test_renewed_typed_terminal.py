"""The shared-wire closing quarter is data, independent of the old OI lease."""
from dataclasses import replace
from types import SimpleNamespace as N
from causal_bars import CausalBars,MINUTE,QUARTER
from coordinator import Scope
from native_primary_lane import NativePrimaryLane
from primary_only_route import PrimaryMinuteJob
from typed_terminal_receipt import received_terminal

E=1796244300000
start=E-QUARTER
sym='FIXTUREUSDT'
pair='FIXTURE/USDT:USDT'
old=Scope(pair,sym,12872,E,E+13394)
new=Scope(pair,sym,12873,E,E+60000)
now=[E+6926]
current=[old]
fact=N(symbol=sym,generation=old.generation,boundary=E)
db=CausalBars(':memory:')
bot=N(config={'dry_run':True})
plan=N(current=lambda s,t:s is current[0] and t<s.expires,last={})
owner=N(run=N(wall=lambda:now[0],closed=False,queue=N(inflight={},protection_due=lambda:False),plan=plan),
        worker=N(freqtrade=bot),minute_admission=N(cycle_headroom=lambda:True),tap=N(current=lambda f:f is fact),store=db)
lane=NativePrimaryLane(owner,lambda _:None)
j=PrimaryMinuteJob(sym,old.generation,E,old.expires,start,E,'a'*32)
token=N(ticket=j.ticket)
rows=[[t,'100','101','99','100','10',t+MINUTE-1,'1000',1,'0','0','0'] for t in range(start,E,MINUTE)]
proof=received_terminal(j,token,dict(status=200,wire_ms=E+2318,received=E+2497,rows=rows),E+2310,now[0],lambda t:t is token)
assert proof is not None
lane.complete(j,N(fact=fact,scope=old,projection_only=True,rpd_refill=False),proof)
assert len(db.range(sym,MINUTE,start,E,now[0]))==15 and lane.typed_terminal_receipt(old,now[0]) is proof
now[0]=E+21156
current[0]=new
assert lane.typed_terminal_receipt(new,now[0]) is None, 'C11_EXPIRED_LEASE_REGAINED_TRANSPORT_AUTHORITY'
from threading import get_ident
from causal_bars import ClosedBar,FIVE
from unified_owner import UnifiedScheduler
from warm_release_binding import WarmReleaseBinding
authority=lambda s,t:plan.current(s,t)
candidate=N(pair=pair,symbol=sym,generation=new.generation)
plan.accepted_candidate=lambda s:candidate if s is new else None
plan.checkpoint_cursor=lambda *a:start
plan.provisional_scope=lambda *a:new
plan.confirmed_readable_scope=lambda *a:None
plan.can_rebind_provisional=lambda a,b,t:a is old and b is new and authority(b,t)
bot.native_paper_exchange=lambda:True
bot._owned_revisit_reconciled=True
bot._owned_revisit_protection_completed=True
sc=object.__new__(UnifiedScheduler)
sc.thread=get_ident(); sc.closed=False; sc.wall=lambda:now[0]; sc.marker=(new.generation,E)
sc.plan=plan; sc.worker=owner.worker; sc.first_gate=None
sc.isolated_history=N(primary_admission=lane)
sc.adapter=N(ready=N(store=db,authority=authority,effective_expiry=lambda s,t:s.expires,latency_budget=1))
sc.commit_and_decide=N(remaining=lambda:500)
# Native owner has moved its cover, but the old offer had no proof to send.
sc.covers={'renewed':new}; sc.tickets={}; sc.queue=N(accept_completed_original_scope=lambda *_:None)
sc.warm=WarmReleaseBinding(sc)
sc.warm.selected.add(new)
sc.warm._preview=lambda *_:None
prefix5=tuple(ClosedBar(t,t+FIVE,100.,101.,99.,100.,50.,5000.) for t in range(start-3*FIVE,start,FIVE))
prefix15=tuple(ClosedBar(t,t+QUARTER,100.,101.,99.,100.+.1*((t//QUARTER)%9-4),150.,15000.) for t in range(start-259*QUARTER,start,QUARTER))
sc.warm.prefix[new]=(prefix5,prefix15)
sc.warm.eligible=lambda s,a:s is new and a==start
assert sc.revisit_ready(old,pair,E), 'C11_NO_ORIGINAL_REVISIT_DESPITE_ADMITTED_TERMINAL_AND_CURRENT_RENEWAL'
assert sc.warm.prepared[1] is new and sc.warm.prepared[2].raw==proof.raw
read=getattr(lane,'renewed_terminal_input',None)
assert callable(read), 'C11_PERSISTED_TYPED_TERMINAL_UNAVAILABLE_AFTER_GENERATION_ROTATION'
auth=lambda:plan.current(new,now[0])
v=read(new,now[0],auth)
assert v and v.raw==proof.raw and v.arrived_ms==E+2497 and v.received_ms==E+6926
assert read(new,now[0],lambda:False) is None, 'C11_REMOVED_CANDIDATE_ADOPTED_RETAINED_ROWS'
assert read(replace(new,symbol='OTHERUSDT'),now[0],auth) is None
assert read(replace(new,end=new.end+QUARTER),now[0],auth) is None
assert read(old,now[0],auth) is None
assert read(new,E+60000,auth) is None
# Use the actual warm publisher, durable RPD recurrence and original gate.
from pandas import DataFrame,to_datetime
from causal_bars import SegmentStart
from rpd_checkpoint import RpdState
db.record(sym,QUARTER,prefix15)
origin=E-260*QUARTER
seg=SegmentStart(sym,origin,origin)
db.set_segment(seg)
rpd=RpdState.start(seg)
for t in range(origin,start,FIVE):
    rpd.advance(ClosedBar(t,t+FIVE,100.,101.,99.,100.,50.,5000.),t+FIVE)
with db.db:db.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(sym,rpd.pack()))
quarters=sc.warm.frame(old)
assert len(quarters)==260, 'C11_RENEWED_TYPED_TERMINAL_NO_DURABLE_STRATEGY_FRAME'
frame=DataFrame([(to_datetime(b.open_ms,unit='ms',utc=True),*b.payload()[:5]) for b in quarters],
                 columns=['date','open','high','low','close','volume'])
calls=[]
def strategy():
    assert bot._c11_native_primary_handoff.resolve(pair,candidate,E) is not None
    calls.append('original')
    return True
sc.commit_and_decide.wants_multilane=lambda *_:False
sc.plan.protective_reconciled=lambda *_:True
status,result=sc.warm.publish(new,lambda:frame,strategy)
assert (status,result,calls)==('ORIGINAL_NATIVE_CALLBACK',True,['original']),(
    'C11_RENEWED_TYPED_TERMINAL_NO_ORIGINAL_CALLBACK',status)
assert sc.warm.publish(new,lambda:frame,strategy)[0]=='HOLD_ALREADY_DRAINED'
assert calls==['original']
# A conflicting or missing durable row does not become a trusted observation.
with db.db:db.db.execute('UPDATE candle SET close=100.1 WHERE symbol=? AND width=? AND open_ms=?',(sym,MINUTE,start))
assert read(new,now[0],auth) is None, 'C11_RETAINED_TERMINAL_CANONICAL_CONFLICT_PASSED'
print('C11_TYPED_TERMINAL_RENEWAL_DATA_ONLY_WITH_CURRENT_AUTHORITY')
