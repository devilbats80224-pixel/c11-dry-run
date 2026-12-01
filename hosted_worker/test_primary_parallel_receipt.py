from pathlib import Path
import sys
from types import SimpleNamespace
from time import monotonic

root=Path(__file__).parent/"source"
sys.path[:0]=[str(root/"c11_owned_modules"),str(root/"c11_worker")]
end=3_600_000


def already_granted_primary_terminal_survives_same_scope_original_wire():
    sys.path[:0] = [str(root.parent.parent / "native_ccxt_projection"), str(root / "c11_worker" / "ports")]

    from causal_bars import CausalBars
    from native_primary_lane import NativePrimaryLane
    from primary_only_route import PrimaryMinuteJob
    from shared_history_forwarder import SharedHistoryForwarder

    sym='SYNTHUSDT'
    fact=SimpleNamespace(symbol=sym,generation=1,boundary=end)
    scope=SimpleNamespace(symbol=sym,pair='SYNTH/USDT:USDT',generation=1,end=end,expires=end+40_000)
    held=SimpleNamespace(current=True)
    inflight={}
    store=CausalBars(":memory:")
    owner=SimpleNamespace(
        run=SimpleNamespace(wall=lambda:end+11_000,closed=False,
                            queue=SimpleNamespace(inflight=inflight,protection_due=lambda:False),
                            plan=SimpleNamespace(current=lambda s,now: s is scope and held.current,last={})),
        worker=SimpleNamespace(freqtrade=SimpleNamespace(config={'dry_run':True})),
        minute_admission=SimpleNamespace(cycle_headroom=lambda:True),
        tap=SimpleNamespace(current=lambda f:f is fact and held.current),
        store=store)
    native=NativePrimaryLane(owner,lambda _:None)
    witness=SimpleNamespace(fact=fact,scope=scope,projection_only=False,rpd_refill=False)
    job=PrimaryMinuteJob(sym,1,end,end+40_000,end-900_000,end,'a'*32)
    assert native.authority(job,witness)
    inflight['original']=(SimpleNamespace(symbol=sym,end=end),None,None)
    owner.run.plan.last[(scope.generation,scope.end,scope.pair)]=end+8_500
    # Synthetic offsets match the observed ordering: grant ~+8 s,
    # HTTP 200 ~+8.1 s, owner reads ~+11 s before rank renewal.
    assert not native.authority(job,witness), 'NO_NEW_OVERLAPPING_GO'
    rows=[[t,'100','104','99','101','10',t+60_000-1,'1000',5,'4','400','0']
          for t in range(job.start,job.stop,60_000)]
    data=(end+8_000,end+8_100,rows)
    wire=SharedHistoryForwarder(SimpleNamespace(already_sent=lambda token:True,
                                release_if_never_sent=lambda token:None),owner.run.wall,start=lambda:None)
    wire.pump=lambda:None
    lane=wire.lane(lambda job:native.authority(job,witness))
    lane.receipt_authority=lambda job,grant:native.receipt_authority(job,witness,grant)
    lane.tag='synthetic-lane'
    wire.waiting[lane.tag]=[lane,job,SimpleNamespace(ticket=job.ticket),monotonic()+12,data[0]]
    native.pending.pending[(sym,job.start,job.stop)]=(job,witness,lane)
    wire.inbound(dict(tag=lane.tag,status=200,used=3,rows=rows,wire_ms=data[0],received=data[1]))
    native.pending.drain(native.complete)
    landed=store.range(sym,60_000,job.start,job.stop,owner.run.wall())
    assert len(landed)==15, ('C11_GRANTED_TERMINAL_PRIMARY_LOST_DURING_ORIGINAL_WIRE',len(landed))
    assert not store.range(sym,900_000,job.start,job.stop,owner.run.wall()),'C11_OVERLAP_CREATED_WIDE_BAR'
    held.current=False
    assert not native.receipt_authority(job,witness,data[0]),'C11_REMOVED_SCOPE_MUST_NOT_PERSIST'
    assert not native._typed_evidence,'C11_OVERLAP_CANNOT_MINT_TYPED_ENTRY_AUTHORITY'


already_granted_primary_terminal_survives_same_scope_original_wire()
print('C11_GRANTED_TERMINAL_DATA_SHARES_ORIGINAL_WIRE_PASS')
