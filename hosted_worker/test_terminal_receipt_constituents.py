"""No whole-quarter resend for one missing minute; fragment seals never invent originals."""
from pathlib import Path
import sys
from time import monotonic
from types import SimpleNamespace as N
root=Path(__file__).parent/'source'
sys.path[:0]=[str(root/'c11_owned_modules'),str(root/'c11_worker'),
              str(root/'c11_worker'/'ports'),str(root.parent.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q,FIVE as F,SegmentStart
from coordinator import Scope
from shared_native_budget import SharedNativeBudget
from rpd_checkpoint import RpdState
from warm_release_binding import WarmReleaseBinding
from native_primary_lane import NativePrimaryLane
from primary_only_route import PrimaryMinuteJob
from shared_history_forwarder import SharedHistoryForwarder
E=Q*900
start=E-Q
hole=E-2*M
clock=E+11000
sym='SYNTHUSDT'
scope=Scope('SYNTH/USDT:USDT',sym,10,E,E+40_000)
fact=N(symbol=sym,generation=10,boundary=E)
store=CausalBars(':memory:')
owner=N(run=N(wall=lambda:clock,closed=False,queue=N(inflight={},protection_due=lambda:False),
              plan=N(current=lambda s,now:s is scope,last={})),
        worker=N(freqtrade=N(config={'dry_run':True})),minute_admission=N(cycle_headroom=lambda:True),
        tap=N(current=lambda f:f is fact),store=store)
lane=NativePrimaryLane(owner,lambda _:None)
witness=N(fact=fact,scope=scope,projection_only=False,rpd_refill=False)
def request_times():
    spans=tuple(lane.exact_primary_pages(sym,E,clock,{start},()))
    return [t for a,b,_ in spans for t in range(a,b,M)]
# Existing canonical bars alone can avoid duplicate wire, but cannot mint typed source proof.
store.record(sym,M,tuple(ClosedBar(t,t+M,100.,101.,99.,100.,10.,1000.)
                         for t in range(start,E,M) if t!=hole))
assert request_times()==[hole],('C11_TERMINAL_REQUESTED_ALREADY_CONFIRMED_MINUTES',len(request_times()))
assert not lane.typed_terminal_receipt(scope,clock)
db=CausalBars(':memory:')
owner.store=db
meter=SharedNativeBudget(owner.run.wall)
meter.set_scope(scope.generation,E)
wire=SharedHistoryForwarder(meter,owner.run.wall,start=lambda:None)
wire.pump=lambda:None
def receive(a,b,token,returned=None):
    global clock
    later=clock
    clock=E+8000
    job=PrimaryMinuteJob(sym,10,E,scope.expires,a,b,token,True)
    socket=wire.lane(lambda job:lane.authority(job,witness))
    socket.tag=token
    socket.receipt_authority=lambda j,at:lane.receipt_authority(j,witness,at)
    hold=meter.try_reserve_history(job,cold_current=socket.authority)
    assert hold is not None and hold.ticket==token
    if token!='f'*32:
        assert meter.claim_history_send(hold,job,cold_current=socket.authority)
    wire.waiting[token]=[socket,job,hold,monotonic()+2,clock]
    clock=later
    lane.pending.pending[(sym,a,b)]=(job,witness,socket)
    rows=[[t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0'] for t in (range(a,b,M) if returned is None else returned)]
    wire.inbound(dict(tag=token,status=200,used=3,rows=rows,wire_ms=E+8010,received=E+8100))
    lane.pending.drain(lane.complete)
remainder=[hole-M,hole]
receive(start,hole,'a'*32,tuple(range(start,hole-M,M)))  # valid short response
receive(hole+M,E,'b'*32)
assert request_times()==remainder and not lane.typed_terminal_receipt(scope,clock)
receive(remainder[0],hole+M,'f'*32)
assert request_times()==remainder and not lane.typed_terminal_receipt(scope,clock), 'C11_UNCHARGED_FRAGMENT_MINTED_CUSTODY'
# Same owner clock and SQLite: an independent second symbol needs one
# direct 15m while this original 1m proof still has an unfilled constituent.
from unittest.mock import patch
from native_candles import NativeCandles
alt='ALTUSDT'
altpair='ALT/USDT:USDT'
missing_quarter=E-61*Q
db.record(alt,Q,tuple(ClosedBar(t,t+Q,90.,91.,89.,90.,150.,13500.)
                       for t in range(E-260*Q,E,Q) if t!=missing_quarter))
db.record(alt,M,tuple(ClosedBar(t,t+M,90.,91.,89.,90.,10.,900.) for t in range(start,E,M)))
market=dict(id=alt,symbol=altpair,active=True,swap=True,linear=True,settle='USDT',quote='USDT')
altfact=N(symbol=alt,pair=altpair,expires_ns=50_000_000)
latest=[]
def backup(params):
    latest.append((params['symbol'],params['interval'],params['startTime'],params['limit']))
    return [[missing_quarter,'90','91','89','90','150',missing_quarter+Q-1,'13500',1,'0','0','0']]
altbot=N(exchange=N(markets={altpair:market},_api=N(fapiPublicGetKlines=backup)),
         observed_ranked=lambda row:row is altfact,feed=N(latest_owner_observation=(altfact,)),
         _c11_owned_data_lane=N(covers_native_public=lambda *_:False,covers_native_interval=lambda *_:False))
native=NativeCandles(db)
with patch('native_candles.time.time_ns',return_value=clock*1_000_000), \
     patch('native_candles.time.monotonic_ns',return_value=1_000):
    native.update_nw(altbot,altpair,alt,E)
    native.update_nw(altbot,altpair,alt,E)
assert latest==[(alt,'15m',missing_quarter,1)], 'C11_MIXED_15M_BACKUP_OVEREAGER'
assert not db.range(alt,M,missing_quarter,missing_quarter+Q,clock), 'C11_MIXED_BACKUP_CREATED_FAKE_1M'
assert request_times()==remainder and not lane.typed_terminal_receipt(scope,clock)
receive(remainder[0],hole+M,'c'*32)
seal=lane.typed_terminal_receipt(scope,clock)
assert seal is not None and tuple(r[0] for r in seal.raw)==tuple(range(start,E,M)), 'C11_EXACT_TERMINAL_CONSTITUENTS_DID_NOT_COMPOSE'
assert not lane.typed_terminal_receipt(N(**(vars(scope)|{'generation':11})),clock)
assert not lane.typed_terminal_receipt(N(**(vars(scope)|{'pair':'BAD/USDT:USDT'})),clock)
assert not lane.typed_terminal_receipt(scope,scope.expires)
# Exercise the actual warm path and projection, not just a data fixture.
history=E-260*Q
db.record(sym,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.+.1*((t//Q)%9-4),150.,15000.)
                       for t in range(history,start,Q)))
segment=SegmentStart(sym,history,history)
db.set_segment(segment)
st=RpdState.start(segment)
for t in range(history,start,F):
    st.advance(ClosedBar(t,t+F,100.,101.,99.,100.,50.,5000.),t+F)
with db.db:db.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(sym,st.pack()))
bot=owner.worker.freqtrade
bot.native_paper_exchange=lambda:True
bot._owned_revisit_reconciled=True
bot._owned_revisit_protection_completed=True
candidate=N(pair=scope.pair,symbol=sym,generation=scope.generation)
owner.run.plan.accepted_candidate=lambda _:candidate
sc=N(worker=owner.worker,plan=owner.run.plan,adapter=N(ready=N(
    store=db,authority=lambda s,t:s is scope and t<s.expires,
    effective_expiry=lambda s,_:s.expires,latency_budget=30)),wall=lambda:clock,
    marker=(scope.generation,E),covers={},commit_and_decide=N(wants_multilane=lambda _:False,remaining=lambda:500),
    typed_warm_terminal=lane.typed_terminal_receipt)
warm=WarmReleaseBinding(sc)
assert warm.eligible(scope,start) and warm.prepare_typed(scope,scope)
quarters=warm.frame(scope)
assert quarters
import pandas as pd
frame=pd.DataFrame([(b.open_ms,b.op,b.high,b.low,b.close,b.volume) for b in quarters],
                   columns=['date','open','high','low','close','volume'])
frame['date']=pd.to_datetime(frame['date'],unit='ms',utc=True)
calls=[]
def cb():
    assert bot._c11_native_primary_handoff.resolve(scope.pair,candidate,E) is not None
    calls.append(E)
status,_=warm.publish(scope,lambda:frame,cb)
assert status=='ORIGINAL_NATIVE_CALLBACK', ('C11_TYPED_CONSTITUENTS_NO_NATIVE_CALLBACK',status)
assert warm.publish(scope,lambda:frame,cb)[0]=='HOLD_ALREADY_DRAINED' and calls==[E]
assert len(meter.sent)==3, 'C11_TYPED_CONSTITUENTS_DUPLICATE_SEND'
print('C11_TYPED_TERMINAL_CONSTITUENT_PROOF_FROM_EXACT_CHARGED_TIMESTAMPS')
