"""An immutable original ticket can have a stricter actual cutoff than its field."""
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N
import sys

root=Path(__file__).parent/'source'
sys.path[:0]=[str(root/'c11_owned_modules'),str(root/'c11_worker'),
              str(root/'c11_worker'/'ports'),str(root.parent.parent/'native_ccxt_projection')]
from adapter import StrictInitialReadyAdapter
from capture import Capture,query_for
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q,FIVE as F,SegmentStart
from rpd_checkpoint import RpdState
from compiled_candidate_factory import OriginalPlan
from coordinator import Ready
from native_shadow_queue import Receipt
from warm_release_binding import WarmReleaseBinding

E=Q*900
g=2
sym='SYNTHUSDT'
pair='SYNTH/USDT:USDT'
now=[E+8000]
drift=[0]
clock=lambda:now[0]
facts=N(symbol=sym,pair=pair,rank=3,ratio=Decimal('.31'),generation=g,
        received_at=1,expires_ns=(E+40577)*1_000_000)
bot=N(config={'dry_run':True},feed=N(latest_owner_observation=(facts,)),
      _owned_revisit_reconciled=True,_owned_revisit_protection_completed=True)
bot.observed_ranked=lambda row:row in bot.feed.latest_owner_observation
worker=N(freqtrade=bot)
plan=OriginalPlan(worker,clock,lambda:clock()*1_000_000+drift[0],lambda *args:E-Q)
store=CausalBars(':memory:')
start=E-260*Q
store.record(sym,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.+.1*((t//Q)%9-4),150.,15000.)
                         for t in range(start,E-Q,Q)))
segment=SegmentStart(sym,start,start)
store.set_segment(segment)
state=RpdState.start(segment)
for t in range(start,E-Q,F):
    state.advance(ClosedBar(t,t+F,100.,101.,99.,100.,50.,5000.),t+F)
with store.db:
    store.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(sym,state.pack()))
capture=Capture(E,clock)
ready=Ready(wall=clock,authority=plan.current,original_store=store,effective_expiry=plan.effective_expiry)
adapter=StrictInitialReadyAdapter(ready,clock,capture)
events=[]
owner=N(worker=worker,wall=clock,plan=plan,adapter=adapter,marker=(g,E),
        commit_and_decide=N(wants_multilane=lambda _:False,remaining=lambda:500),
        queue=N(accept_completed_original_scope=lambda *_:False),
        _transition=lambda _scope,label:events.append(label))
warm=WarmReleaseBinding(owner)
plan.warm_prepare=warm.eligible
plan.warm_minute_span=warm.minute_span
task,scope,key=plan(bot)[2][0]
assert scope.expires==E+40577
now[0]=E+8100
drift[0]=1_000_000
first=plan.provisional_scope(pair,E)
assert first.expires==E+40576
assert plan(bot)[2][0][1] is scope and plan.effective_expiry(scope,clock())==first.expires
assert adapter.reset(g,E) and adapter.register_original_dispatch(task,scope,key)
query=query_for(task)
rows=tuple((t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0')
           for t in range(int(query['startTime']),E,M))
arrival=E+11021
now[0]=E+15411
native=Receipt(task,key,task.request,arrival,arrival-task.request,200,None,None,rows)
trace=dict(method='GET',scheme='https',host='fapi.binance.com',path='/fapi/v1/klines',
           initial_request_uses_tls_verification=True,status=200,request_query=query,
           request_time_ms=task.request,response_time_ms=arrival)
capture.records[key]=capture.record(native,trace)
assert adapter.accept_native(native)
owner.covers={(sym,M,E-30*M,E,30):scope}
owner.tickets={(sym,M,E-30*M,E,30):key}
scope_key=(g,E,pair)
identity,floor=plan.strict_retry[scope_key]
plan.strict_retry[scope_key]=(identity,scope.expires)
drift[0]=0
assert warm.revisit(first,pair,E) is False
assert events==['WARM_REVISIT_SCOPE_NOT_OWNED'], ('C11_WARM_GENUINELY_WIDER_SCOPE_ADMITTED',events)
events.clear()
del owner.plan
assert warm.revisit(first,pair,E) is False
assert events==['WARM_REVISIT_SCOPE_NOT_OWNED'], ('C11_WARM_NO_PLAN_OWNERSHIP_NOT_FAIL_CLOSED',events)
owner.plan=plan
events.clear()
plan.strict_retry[scope_key]=(identity,floor)
drift[0]=1_000_000
assert warm.revisit(first,pair,E) is True, ('C11_WARM_REVISIT_RAW_DEADLINE_IGNORED_STRICT_CAP',events)
canonical=warm.frame(first)
assert canonical, 'C11_WARM_REVISIT_EXACT_FRAME_NOT_DURABLE'
assert store.range(sym,M,E-Q,E,clock())
import pandas as pd
frame=pd.DataFrame([(b.open_ms,b.op,b.high,b.low,b.close,b.volume) for b in canonical],
                   columns=['date','open','high','low','close','volume'])
frame['date']=pd.to_datetime(frame['date'],unit='ms',utc=True)
called=[]
def callback():
    assert bot._c11_native_primary_handoff.resolve(pair,facts,E) is not None
    called.append(E)
    return store.recent_primary(sym,E,clock())[2].status
status,result=warm.publish(scope,lambda:frame,callback)
assert status=='ORIGINAL_NATIVE_CALLBACK' and result in ('NO_SIGNAL','NW15_PRIMARY_SIGNAL'), (
       'C11_WARM_EFFECTIVE_DEADLINE_CALLBACK_NOT_DELIVERED',status)
assert warm.publish(scope,lambda:frame,callback)[0]=='HOLD_ALREADY_DRAINED'
assert called==[E] and plan.ticket_counter==1 and tuple(capture.records)==(key,), (
       'C11_WARM_EFFECTIVE_DEADLINE_CALLBACK_OR_RECEIPT_DUPLICATED',len(called),plan.ticket_counter)
now[0]=first.expires
assert not warm.frame_current(first), 'C11_WARM_FIRST_DEADLINE_WAS_EXTENDED'
print('C11_WARM_REVISIT_ACTUAL_DEADLINE_NOT_IMMUTABLE_TICKET_FIELD')

# An older probe may have a broader still-current publication cap, yet the
# actual native HOLD must bind the narrower observed lease before any wire.
for drift_ms in (1,22,107):
    now[0]=E+12000
    drift[0]=0
    late_plan=OriginalPlan(worker,clock,lambda:clock()*1_000_000+drift[0],lambda *args:E-Q)
    probe=late_plan.provisional_scope(pair,E)
    assert probe and probe.expires==E+40577
    drift[0]=drift_ms*1_000_000
    held=late_plan.provisional_scope(pair,E)
    assert held and held.expires==E+40577-drift_ms
    late_plan.remember_original_warm_offer(held)
    drift[0]=0
    late_plan.warm_prepare=lambda *_:True
    changed=N(**(vars(facts)|{'received_at':'different source'}))
    bot.feed.latest_owner_observation=(changed,)
    assert not late_plan(bot)[2], 'C11_CHANGED_PUBLICATION_INHERITED_OLD_HOLD'
    bot.feed.latest_owner_observation=(facts,)
    late_task,late_scope,_=late_plan(bot)[2][0]
    assert late_task.deadline==late_scope.expires==held.expires, (
        'C11_DELAYED_ORIGINAL_WIRE_EXCEEDED_EXACT_FIRST_HOLD',late_scope.expires,held.expires)
    assert late_plan.ticket_counter==1
    now[0]=held.expires
    assert not late_plan(bot)[2]
print('C11_DELAYED_WARM_FIRST_HOLD_CEILING_PREVENTS_WIDER_ORIGINAL_WIRE')
