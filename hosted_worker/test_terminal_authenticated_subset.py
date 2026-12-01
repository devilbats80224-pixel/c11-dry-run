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
