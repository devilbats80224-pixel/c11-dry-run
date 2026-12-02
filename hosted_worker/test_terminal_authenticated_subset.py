"""No whole-quarter resend for one missing minute; fragment seals never invent originals."""
from pathlib import Path
import sys
from time import monotonic
from types import SimpleNamespace as N,ModuleType
root=Path(__file__).parent/'source'
sys.path[:0]=[str(root/'c11_owned_modules'),str(root/'c11_worker'),
              str(root/'c11_worker'/'ports'),str(root/'c11_background_review'),str(root.parent.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q
from coordinator import Scope
from shared_native_budget import SharedNativeBudget
from native_primary_lane import NativePrimaryLane
from primary_only_route import PrimaryMinuteJob
from shared_history_forwarder import SharedHistoryForwarder
E=Q*900
start=E-Q
hole=E-4*M
lo,hi=hole-M,hole+M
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
witness=N(symbol=sym,fact=fact,scope=scope,projection_only=False,rpd_refill=False)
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
def receive(a,b,token,subset=None):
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
    rows=[[t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0'] for t in (range(a,b,M) if subset is None else subset)]
    wire.inbound(dict(tag=token,status=200,used=3,rows=rows,wire_ms=E+8010,received=E+8100))
    lane.pending.drain(lane.complete)
receive(start,lo,'a'*32)
receive(hi+M,E,'b'*32)
assert request_times()==[lo,hole,hi] and not lane.typed_terminal_receipt(scope,clock)
receive(lo,hi+M,'d'*32,(lo,hi))
assert request_times()==[hole], ('C11_VALIDATED_TERMINAL_PARTIAL_NOT_RETAINED',request_times())
assert db.range(sym,M,lo,lo+M,clock) and db.range(sym,M,hi,hi+M,clock)
assert not lane.typed_terminal_receipt(scope,clock)
receive(hole,hole+M,'e'*32,(hole+M,))
assert request_times()==[hole], 'C11_OUTSIDE_REQUEST_MINUTE_ACCEPTED'
receive(hole,hole+M,'c'*32)
seal=lane.typed_terminal_receipt(scope,clock)
assert seal is not None and tuple(row[0] for row in seal.raw)==tuple(range(start,E,M))
assert request_times()==[] and len(meter.sent)==5
assert not lane.typed_terminal_receipt(scope,scope.expires)
print('C11_TERMINAL_PHYSICAL_SUBSET_RECALC_ONLY_ACTUAL_REMAINDER')


# Ordinary owner planned its 1m ticket after 11 authenticated rows and
# independent HTTP headers for one other minute. The still missing ranges
# have no reservation. Preserve original scope; ask only for actual gaps.
from unittest.mock import patch
db=CausalBars(':memory:')
owner.store=db
lane=NativePrimaryLane(owner,lambda _:None)
a,b,c,d=(start+2*M,start+3*M,start+7*M,start+11*M)
new_missing={a,b,c,d}
for boundary, index in (((start,a),1),((b+M,c),2),((c+M,d),3),((d+M,E),4)):
    receive(*boundary,str(index)*32)
assert request_times()==sorted(new_missing)
assert not lane.typed_terminal_receipt(scope,clock)
wire.start=lambda:object()  # synthetic child; use genuine parent offer/ready/headers/receipt IPC
lane.pending.make=wire.lane
physical=PrimaryMinuteJob(sym,scope.generation,E,scope.expires,c,c+M,'6'*32,True)
assert lane.pending.offer(physical,witness)
peer=lane.pending.pending[sym,c,c+M][2]
def ready_and_headers(socket):
    global clock
    wire.inbound(dict(ready=socket.tag,abi=3))
    grant=wire.waiting[socket.tag][4]
    assert grant is not None
    clock=grant+3
    wire.inbound(dict(wire_started=socket.tag,wire_ms=grant+1,headers_ms=grant+2))
    assert socket.tag in wire.physical
ready_and_headers(peer)
owner.run.plan.last[(scope.generation,E,scope.pair)]='native-ticket-not-registered'
assert lane.defer_native_for_headers(scope,original_until=E+15_000), 'C11_SPARSE_OWNED_WINDOW_NOT_DEFERRED'
lane.resume_deferred_native(scope)
lane.resume_deferred_native(scope)
assert set(lane.pending.pending)=={(sym,c,c+M),(sym,a,b+M),(sym,d,d+M)}
assert not lane.typed_terminal_receipt(scope,clock), 'C11_INFLIGHT_MUST_NOT_MINT_PROOF'
owner.tap.current=lambda _:False
with patch.object(lane.pending,'offer',side_effect=AssertionError('C11_ROLLED_OWNER_SENT_WIRE')):
    lane.resume_deferred_native(scope)
    assert not lane.defer_native_for_headers(scope,original_until=E+15_000)
owner.tap.current=lambda f:f is fact
for left,right in ((a,b+M),(d,d+M)):
    ready_and_headers(lane.pending.pending[sym,left,right][2])
def resolve(left,right,opens):
    socket=lane.pending.pending[sym,left,right][2]
    tag=socket.tag
    grant=wire.waiting[tag][4]
    assert tag in wire.physical and grant is not None
    rows=[[t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0'] for t in opens]
    wire.inbound(dict(tag=tag,status=200,used=3,rows=rows,wire_ms=grant+1,received=grant+2))
    lane.pending.drain(lane.complete)
resolve(a,b+M,(a,))
resolve(c,c+M,(c,))
resolve(d,d+M,(d,))
assert request_times()==[b]
assert not lane.typed_terminal_receipt(scope,clock)
lane.resume_deferred_native(scope)
lane.resume_deferred_native(scope)
assert set(lane.pending.pending)=={(sym,b,b+M)}
ready_and_headers(lane.pending.pending[sym,b,b+M][2])
resolve(b,b+M,(b,))
assert not lane.pending.pending
restored=lane.typed_terminal_receipt(scope,clock)
assert restored is not None and len(restored.raw)==15
assert restored.matches_scope(scope,clock)
assert not restored.matches_scope(Scope(scope.pair,sym,11,E,scope.expires),clock)
assert not restored.matches_scope(Scope('WRONG/USDT:USDT',sym,10,E,scope.expires),clock)
assert not restored.matches_scope(scope,scope.expires)
print('C11_SPARSE_CURRENT_TERMINAL_WINDOW_REUSES_PROOF_AND_PHYSICAL_PARTIAL_WITHOUT_DUPLICATE')

# Hosted container: run canonical handoff and real original C11 strategy
# decision from the admitted sparse rows. Local source-only checks do not
# stand in for this assertion because the image owns the Freqtrade ABI.
if Path('/opt/c11_worker/strategy').is_dir():
    from decimal import Decimal
    from pandas import DataFrame,to_datetime
    sys.path.insert(0,'/opt/c11_worker/strategy')
    from C11NativePaperCandidate import C11NativePaperCandidate
    from c11_primary_decision_seam_v1.primary_seam import BoundOI
    from native_entry_owner import NativeEntryOwner
    from rpd_checkpoint import RpdState
    from causal_bars import FIVE as F,SegmentStart
    from warm_release_binding import WarmReleaseBinding
    history=E-260*Q
    db.record(sym,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.+.1*((t//Q)%9-4),150.,15000.)
                           for t in range(history,start,Q)))
    seg=SegmentStart(sym,history,history)
    db.set_segment(seg)
    checkpoint=RpdState.start(seg)
    for t in range(history,start,F):
        checkpoint.advance(ClosedBar(t,t+F,100.,101.,99.,100.,50.,5000.),t+F)
    with db.db:
        db.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(sym,checkpoint.pack()))
    bot=owner.worker.freqtrade
    bot.native_paper_exchange=lambda:True
    bot._owned_revisit_reconciled=bot._owned_revisit_protection_completed=True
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
    assert len(quarters)==260,'C11_SPARSE_CANONICAL_FRAME_NOT_COMMITTED'
    frame=DataFrame([(b.open_ms,b.op,b.high,b.low,b.close,b.volume) for b in quarters],
                    columns=['date','open','high','low','close','volume'])
    frame['date']=to_datetime(frame['date'],unit='ms',utc=True)
    strategy=object.__new__(C11NativePaperCandidate)
    calls=[]
    verified_inputs=[]
    def primary_inputs(pair):
        evidence=bot._c11_native_primary_handoff.resolve(pair,candidate,E)
        assert evidence is not None,'C11_SPARSE_CANONICAL_HANDOFF_UNREADABLE'
        quarters,minutes,signal=evidence[0]
        assert len(quarters)==260 and len(minutes)==10 and signal.status in (
            'NO_SIGNAL','NW15_PRIMARY_SIGNAL'),'C11_SPARSE_ORIGINAL_EVIDENCE_INCOMPLETE'
        verified_inputs.append(signal.status)
        inputs=db.inputs(sym,E,clock,primary=evidence[0],state=evidence[1])
        if inputs is None:
            return None  # genuine NO_SIGNAL or original RPD veto, not a fixture-forced decision
        return {**inputs,'bound_oi':BoundOI(inputs['scope'],Decimal('35'),E+2_000,scope.expires),
                'as_of_ms':clock,'valid_until_ms':scope.expires}
    strategy.primary_inputs=primary_inputs
    adviser=NativeEntryOwner(trusted_owner_input=lambda p,end,f,callback:warm.publish(scope,f,callback),
                             record=lambda p,status:calls.append((p,status)))
    result=adviser.advise(strategy,strategy.populate_entry_trend,frame,{'pair':scope.pair})
    again=adviser.advise(strategy,strategy.populate_entry_trend,frame,{'pair':scope.pair})
    assert len(verified_inputs)==1 and calls==[(scope.pair,'ORIGINAL_NATIVE_CALLBACK'),
                (scope.pair,'HOLD_ALREADY_DRAINED')],('C11_SPARSE_ORIGINAL_CALLBACK_NOT_ONCE',calls)
    assert result['enter_long'].iloc[-1] in (0,1) and again['enter_long'].iloc[-1]==0
    print('C11_SPARSE_INSTALLED_ORIGINAL_STRATEGY_ONCE_RETRY_EXACT',flush=True)

# The sealed child's route receives a distinct terminal-only mode flag. Its
# provider contract keeps sparse rows only under the explicitly parsed mode.
import asyncio
from async_native_ccxt import SharedNativeAsync,context
try:
    import stage_pin
except ModuleNotFoundError:
    sys.modules['stage_pin']=ModuleType('stage_pin')  # only the subprocess launcher needs a pin
from shared_history_child import decode_page
async def assert_terminal_child():
    scheduled=PrimaryMinuteJob(sym,10,E,scope.expires,lo,hi+M,'9'*32,True)
    descriptor=scheduled.child()
    assert descriptor.get('terminal_subset') is True and 'sweep_subset' not in descriptor
    params=decode_page(descriptor)
    rows=[[t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0'] for t in (lo,hi)]
    async def provider(query):
        assert query==params
        probe=context.get()
        assert probe.before_wire()
        probe.entered=True;probe.sent=E+8010;probe.status=200;probe.weight=1
        return rows
    peer=SharedNativeAsync.__new__(SharedNativeAsync)
    peer.exchange=N(fapiPublicGetKlines=provider)
    _,dropped=await peer.page(params,lambda:True,bootstrap=True)
    _,allowed=await peer.page(params,lambda:True,bootstrap=True,sweep_subset=descriptor['terminal_subset'])
    assert dropped==() and allowed==tuple(rows), 'C11_TERMINAL_CHILD_SUBSET_NOT_BOUND'
asyncio.run(assert_terminal_child())
print('C11_TERMINAL_CHILD_SUBSET_DESCRIPTOR_AND_PUBLIC_PROVENANCE_PASS')
