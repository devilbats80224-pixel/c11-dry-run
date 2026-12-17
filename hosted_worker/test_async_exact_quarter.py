"""20 retained quarters do not authorize 20 reads; distinct gaps can overlap."""
import sys
from pathlib import Path
from unittest.mock import patch
p=Path(__file__).parent
sys.path[:0]=[str(p/'source/c11_owned_modules'),str(p/'source/c11_worker'),str(p.parent/'native_ccxt_projection')]
sys.path.insert(0,str(p/'source/c11_background_review'))
sys.path.insert(0,str(p/'source/c11_worker/ports'))

try: import stage_pin
except ModuleNotFoundError:
    from types import SimpleNamespace
    sys.modules['stage_pin']=SimpleNamespace(AUTH_SHA=None)

from shared_history_child import decode_page
Q=900_000
E=1000*Q
with patch('shared_history_child.millis',return_value=E+1):
    task=dict(symbol='SYNTHUSDT',start=E-7*Q,stop=E-5*Q,count=2,width=Q,direct_quarter=True)
    got=decode_page(task)
    assert got==dict(symbol='SYNTHUSDT',startTime=E-7*Q,endTime=E-5*Q-1,limit=2,interval='15m'),got

# The real child must physically enter both jobs before either completes.
# Its fake upstream is deliberately blocked, not a single-thread mock list.
import asyncio
import socket
from types import SimpleNamespace as N
from owner_child_protocol import frame, PeerHold
from shared_history_child import serve
def row(t):
    return [t,'100','101','99','100','10',t+Q-1,'1000',1,'0','0','0']

async def physical_overlap():
    a,b=socket.socketpair()
    a.setblocking(False); b.setblocking(False)
    loop=asyncio.get_running_loop()
    accepted=[]; release=asyncio.Event(); overlap=asyncio.Event()
    class Upstream:
        def __init__(self,session): pass
        async def close(self): pass
        async def page(self,params,allow,**kw):
            assert kw==dict(bootstrap=False,sweep_subset=False,direct_quarter=True),kw
            assert allow()
            accepted.append(params)
            if len(accepted)==2:overlap.set()
            await release.wait()
            return N(status=200,weight=17),[row(params['startTime'])]
    with patch('shared_history_child.SharedNativeAsync',Upstream):
      with patch('shared_history_child.millis',return_value=E+10):
        child=asyncio.create_task(serve(b,3,None))
        tags=('a'*32,'b'*32)
        try:
            # Surface child constructor failure directly, not as a READY timeout.
            await asyncio.sleep(0)
            if child.done():
                child.result()
            other=dict(task,symbol='PEERUSDT',start=E-3*Q,stop=E-2*Q,count=1)
            await loop.sock_sendall(a,b''.join(frame(dict(tag=tag,page=p)) for tag,p in zip(tags,(task,other))))
            async def receive(n):
                data=b''
                while data.count(b'\n')<n:data+=await asyncio.wait_for(loop.sock_recv(a,65536),1)
                import json
                return [json.loads(line) for line in data.splitlines()]
            assert {v['ready'] for v in await receive(2)}==set(tags)
            await loop.sock_sendall(a,b''.join(frame(dict(go=tag,until=E+950)) for tag in tags))
            await asyncio.wait_for(overlap.wait(),.5)
            assert {p['symbol'] for p in accepted}=={'SYNTHUSDT','PEERUSDT'}
            release.set()
            result={r['tag']:r for r in await receive(2)}
            assert result[tags[0]]['rows']==[row(E-7*Q)]
            assert result[tags[1]]['rows']==[row(E-3*Q)]
        finally:
            child.cancel()
            await asyncio.gather(child,return_exceptions=True)
            a.close();b.close()
asyncio.run(physical_overlap())
print('C11_ASYNC_DIRECT_15M_INDEPENDENT_WIRE_OVERLAP')

# Real owner-side shared debit, independent tags, and durable exact retries.
from causal_bars import CausalBars,ClosedBar,MINUTE
from shared_native_budget import SharedNativeBudget
from shared_history_forwarder import SharedHistoryForwarder
from direct_quarter_lane import DirectQuarterLane
clock=[E+20]
wall=lambda:clock[0]
mono=lambda:20_000_000
db=CausalBars(':memory:')
meter=SharedNativeBudget(wall)
meter.set_scope(1,E)
wire=SharedHistoryForwarder(meter,wall)
wire.pump=lambda:None
# These owner IPC frames are injected independently from the physical child
# above, so the test covers the real accounting and receipt authority.
wire.start=lambda:None
syms=('SYNTHUSDT','PEERUSDT')
first=E-4*Q
candidates=tuple(N(symbol=s,pair=s+'-pair',generation=1,rank=i+1,ratio=23-i,
                   received_at='same-source',expires_ns=2_000_000_000) for i,s in enumerate(syms))
feed=N(latest_owner_observation=candidates)
bot=N(observed_ranked=lambda c:any(x is c for x in feed.latest_owner_observation),feed=feed,
      _owned_original_cycle_deadline_ns=1_000_000_000,
      policy=N(candles=N(market=lambda *_:None)))
due={(c.pair,c.symbol,E):first for c in candidates}
for sym in syms:
    db.record(sym,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.,10.,1000.)
                          for t in (first+2*Q,first+3*Q)))
owned=DirectQuarterLane(wire,db,wall,mono,lambda *_:False)
owned.cycle(bot,candidates,due)
assert len(wire.waiting)==2
first_tags={j.symbol:tag for tag,(_,j,*_) in wire.waiting.items()}
for tag in first_tags.values():
    wire.inbound(dict(ready=tag,abi=3))
assert all(meter.already_sent(record[2]) for record in wire.waiting.values())
clock[0]+=10
# PEER is no longer current and cannot use SYNTH's late receipt or block it.
# EntryFeed rematerializes a distinct Ranked on each authentic read.
refreshed=N(**vars(candidates[0]))
assert refreshed is not candidates[0]
for field,value in (('generation',2),('rank',8),('received_at','new-source'),
                    ('ratio',91),('expires_ns',mono())):
    changed=N(**(vars(refreshed)|{field:value}))
    feed.latest_owner_observation=(changed,)
    assert not owned._ranked(bot,candidates[0]),field
feed.latest_owner_observation=(refreshed,)
expired=N(**(vars(candidates[0])|{'expires_ns':mono()}))
assert not owned._ranked(bot,expired), 'C11_FRESH_OBSERVATION_EXTENDED_ORIGINAL_LEASE'
for sym,tag in first_tags.items():
    wire.inbound(dict(tag=tag,status=200,used=19,received=wall(),wire_ms=E+22,rows=[row(first)]))
owned.cycle(bot,(refreshed,),due)
assert db.range(syms[0],Q,first,first+Q,wall()) and not db.range(syms[1],Q,first,first+Q,wall())
assert not db.range(syms[0],MINUTE,first,first+MINUTE,wall())
assert len(wire.waiting)==1
tag,(_,retry,*_)=next(iter(wire.waiting.items()))
assert (retry.symbol,retry.start,retry.stop,retry.n)==(syms[0],first+Q,first+2*Q,1)
wire.inbound(dict(ready=tag,abi=3))
clock[0]+=10
wire.inbound(dict(tag=tag,status=200,used=19,received=wall(),wire_ms=E+33,rows=[row(first+Q)]))
owned.cycle(bot,(refreshed,),due)
assert db.range(syms[0],Q,first,E,wall()) and not wire.waiting
print('C11_DIRECT_15M_SHARED_OWNER_PARTIAL_EXACT_RETRY_AND_DROPPED_PEER')
