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
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q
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
store.record(sym,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.,150.,15000.) for t in range(E-260*Q,E-Q,Q)))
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
plan.strict_retry[scope_key]=(identity,floor)
drift[0]=1_000_000
assert warm.revisit(first,pair,E) is True, ('C11_WARM_REVISIT_RAW_DEADLINE_IGNORED_STRICT_CAP',events)
assert warm.frame(first), 'C11_WARM_REVISIT_EXACT_FRAME_NOT_DURABLE'
assert store.range(sym,M,E-Q,E,clock())
now[0]=first.expires
assert not warm.frame_current(first), 'C11_WARM_FIRST_DEADLINE_WAS_EXTENDED'
print('C11_WARM_REVISIT_ACTUAL_DEADLINE_NOT_IMMUTABLE_TICKET_FIELD')
