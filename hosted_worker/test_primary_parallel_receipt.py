from pathlib import Path
import sys
from types import SimpleNamespace
from time import monotonic

root=Path(__file__).parent/"source"
sys.path[:0]=[str(root/"c11_owned_modules"),str(root/"c11_worker")]
end=3_600_000


def already_granted_primary_survives_same_scope_original_wire(*, historical=False, fault=None, delayed_owner=False, drain_buffer=False):
    sys.path[:0] = [str(root.parent.parent / "native_ccxt_projection"), str(root / "c11_worker" / "ports")]

    from causal_bars import CausalBars,ClosedBar
    from native_primary_lane import NativePrimaryLane
    from primary_only_route import PrimaryMinuteJob
    from shared_history_forwarder import SharedHistoryForwarder

    sym='SYNTHUSDT'
    fact=SimpleNamespace(symbol=sym,generation=1,boundary=end)
    assert not (delayed_owner and drain_buffer)
    scope=SimpleNamespace(symbol=sym,pair='SYNTH/USDT:USDT',generation=1,end=end,expires=end+40_000)
    held=SimpleNamespace(current=True)
    if delayed_owner or drain_buffer:
        scope.expires=end+60_000
    now=[end+56_912 if delayed_owner or drain_buffer else end+11_000]
    inflight={}
    store=CausalBars(":memory:")
    owner=SimpleNamespace(
        run=SimpleNamespace(wall=lambda:now[0],closed=False,
                            queue=SimpleNamespace(inflight=inflight,protection_due=lambda:False),
                            plan=SimpleNamespace(current=lambda s,now: s is scope and held.current,last={})),
        worker=SimpleNamespace(freqtrade=SimpleNamespace(config={'dry_run':True})),
        minute_admission=SimpleNamespace(cycle_headroom=lambda:True),
        tap=SimpleNamespace(current=lambda f:f is fact and held.current),
        store=store)
    native=NativePrimaryLane(owner,lambda _:None)
    witness=SimpleNamespace(fact=fact,scope=scope,projection_only=False,rpd_refill=False)
    stop=end-900_000 if historical else end
    job=PrimaryMinuteJob(sym,1,end,scope.expires,stop-900_000,stop,'a'*32)
    assert native.authority(job,witness)
    if not historical and not delayed_owner and not drain_buffer:
        inflight['original']=(SimpleNamespace(symbol=sym,end=end),None,None)
    if not delayed_owner and not drain_buffer:
        owner.run.plan.last[(scope.generation,scope.end,scope.pair)]=end+8_500
    # Synthetic offsets match the observed ordering: grant ~+8 s,
    # HTTP 200 ~+8.1 s, owner reads ~+11 s before rank renewal.
    if not delayed_owner and not drain_buffer:
        assert not native.authority(job,witness), 'NO_NEW_OVERLAPPING_GO'
    rows=[[t,'100','104','99','101','10',t+60_000-1,'1000',5,'4','400','0']
          for t in range(job.start,job.stop,60_000)]
    conflict=job.start+120_000
    if fault=='mixed_terminal':
        store.record(sym,60_000,(ClosedBar(conflict,end+3000,100.,104.,99.,102.,10.,1000.),))
    if delayed_owner or drain_buffer:
        data=(end+56_532,end+56_620,rows)
    else:
        data=(end+8_000,end+8_100,rows)
    if fault=='source':held.current=False
    if fault=='interval':rows[0][0]-=60_000
    wire=SharedHistoryForwarder(SimpleNamespace(already_sent=lambda token:fault!='unmetered',
                                release_if_never_sent=lambda token:None),owner.run.wall,start=lambda:None)
    wire.pump=lambda:None
    lane=wire.lane(lambda job:native.authority(job,witness))
    lane.receipt_authority=lambda job,grant:native.receipt_authority(job,witness,grant)
    lane.tag='synthetic-lane'
    wire.waiting[lane.tag]=[lane,job,SimpleNamespace(ticket='b'*32 if fault=='ticket' else job.ticket),monotonic()+12,data[0]]
    native.pending.pending[(sym,job.start,job.stop)]=(job,witness,lane)
    wire.inbound(dict(tag=lane.tag,status=200,used=3,rows=rows,wire_ms=data[0],received=data[1]))
    if delayed_owner:
        assert lane.result is not None and lane.result[1] is not None, 'C11_FIXTURE_RECEIPT_NOT_ACCEPTED'
        accepted_proof=lane.result[1].source_proof
        now[0]=end+61_671
        if fault=='withdrawn_before_drain':held.current=False
        if fault=='next_close':now[0]=end+900_000
    if drain_buffer:
        assert lane.result is not None and lane.result[1] is not None
        poll_ms=[]
        def next_poll():
            poll_ms.append(now[0])
            now[0]=end+61_671
        wire.pump=next_poll
        # In the old owner phase there was no delivery here: after another
        # lane received bytes this job waited until the next normal poll.
        finish_ready=getattr(native,'drain_buffered',None)
        if finish_ready is not None:
            finish_ready()
        else:
            native.pending.drain(native.complete)
        quarter=store.range(sym,900_000,job.start,job.stop,end+59_999)
        assert len(quarter)==1, ('C11_ACCEPTED_TERMINAL_WAITED_ANOTHER_OWNER_POLL',1,len(quarter),len(poll_ms))
        assert not poll_ms and not native.pending.pending and not wire.waiting
        assert len(store.range(sym,60_000,job.start,job.stop,end+59_999))==15
        return
    native.pending.drain(native.complete)
    landed=store.range(sym,60_000,job.start,job.stop,owner.run.wall())
    expected=15 if fault in (None,'mixed_terminal') else 0
    code='C11_GRANTED_HISTORY_LOST_WHEN_ORIGINAL_PLAN_MINTED' if historical else 'C11_GRANTED_TERMINAL_PRIMARY_LOST_DURING_ORIGINAL_WIRE'
    if delayed_owner:
        code='C11_AUTHENTIC_HTTP_200_BEFORE_EXPIRY_LOST_AT_LATE_OWNER_DRAIN'
    assert len(landed)==expected, (code,fault,expected,len(landed))
    if fault=='mixed_terminal':
        import json
        prior=store.range(sym,60_000,conflict,conflict+60_000,end+56_912)
        assert len(prior)==1 and prior[0].open_ms==conflict and prior[0].close==102
        found=store.db.execute('SELECT opened_ms,proof,visible_ms,canonical,observed_raw '
                               'FROM retained_minute_observation WHERE symbol=?',(sym,)).fetchall()
        assert len(found)==1
        at,pin,visible,before,alternate=found[0]
        assert (at,pin,visible)==(conflict,accepted_proof,end+61_671)
        assert json.loads(before)[4]==102 and json.loads(alternate)[4]=='101'
        assert not native.authority(job,witness), 'C11_LATE_MIXED_RECEIPT_MINTED_ENTRY_AUTHORITY'
        assert [(x.open_ms,x.close,x.received_ms) for x in landed if x.open_ms==conflict]==[(conflict,102,end+3000)]
        assert all(x.received_ms==end+61_671 for x in landed if x.open_ms!=conflict)
    assert not store.range(sym,900_000,job.start,job.stop,owner.run.wall()),'C11_OVERLAP_CREATED_WIDE_BAR'
    if delayed_owner and fault is None:
        assert not store.range(sym,60_000,job.start,job.stop,end+56_912), 'C11_LATE_OWNER_DRAIN_BACKDATED_READABLE_CLOCK'
        assert all(x.received_ms==end+61_671 for x in landed)
        assert not native.authority(job,witness), 'C11_LATE_OWNER_DRAIN_EXTENDED_ORIGINAL_LEASE'
    held.current=False
    assert not native.receipt_authority(job,witness,data[0]),'C11_REMOVED_SCOPE_MUST_NOT_PERSIST'
    assert not native._typed_evidence,'C11_OVERLAP_CANNOT_MINT_TYPED_ENTRY_AUTHORITY'


already_granted_primary_survives_same_scope_original_wire()
for bad in (None,'source','interval','unmetered','ticket'):
    already_granted_primary_survives_same_scope_original_wire(historical=True,fault=bad)
for delayed in (None,'withdrawn_before_drain','next_close','mixed_terminal'):
    already_granted_primary_survives_same_scope_original_wire(delayed_owner=True,fault=delayed)
already_granted_primary_survives_same_scope_original_wire(drain_buffer=True)
print('C11_GRANTED_TERMINAL_DATA_SHARES_ORIGINAL_WIRE_PASS')
