"""Controlled physical child enters wire before native planner acquires same close."""
import asyncio
from pathlib import Path
import sys
from decimal import Decimal
from types import SimpleNamespace as N
from time import monotonic
p=Path(__file__).parent
sys.path[:0]=[str(p/'source/c11_owned_modules'),str(p/'source/c11_worker'),
              str(p/'source/c11_worker/ports'),str(p.parent/'native_ccxt_projection')]
from adapter import StrictInitialReadyAdapter
from async_native_ccxt import SharedNativeAsync,context
from capture import Capture
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q,FIVE as F,SegmentStart
from rpd_checkpoint import RpdState
from compiled_candidate_factory import OriginalPlan
from coordinator import Ready
from native_primary_lane import NativePrimaryLane
from primary_only_route import PrimaryMinuteJob
from shared_history_forwarder import SharedHistoryForwarder
from shared_native_budget import SharedNativeBudget
from unified_owner import UnifiedScheduler

async def race(mode):
    E=Q*900
    g=10
    now=[E+8_000]
    clock=lambda:now[0]
    sym='TESTUSDT';pair='TEST/USDT:USDT'
    other='PEERUSDT';other_pair='PEER/USDT:USDT'
    start=E-260*Q
    store=CausalBars(':memory:')
    for token in (sym,other):
        store.record(token,Q,tuple(ClosedBar(t,t+Q,100.,101.,99.,100.+.1*((t//Q)%9-4),150.,15000.)
                                   for t in range(start,E-Q,Q)))
    seg=SegmentStart(sym,start,start)
    store.set_segment(seg)
    st=RpdState.start(seg)
    for t in range(start,E-Q,F):
        st.advance(ClosedBar(t,t+F,100.,101.,99.,100.,50.,5000.),t+F)
    with store.db:store.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(sym,st.pack()))
    fact=N(symbol=sym,pair=pair,rank=2,ratio=Decimal('.32'),generation=g,boundary=E,
           received_at=1,expires_ns=(E+58_000)*1_000_000)
    other_fact=N(symbol=other,pair=other_pair,rank=3,ratio=Decimal('.3'),generation=g,boundary=E,
                 received_at=2,expires_ns=(E+58_000)*1_000_000)
    bot=N(config={'dry_run':True},feed=N(latest_owner_observation=(fact,other_fact)),
          policy=N(bars=store),native_paper_exchange=lambda:True,
          observed_ranked=lambda row:row is fact or row is other_fact,_owned_revisit_reconciled=True,
          _owned_revisit_protection_completed=True,strategy=N())
    worker=N(freqtrade=bot)
    checkpoint_ready=[False]
    plan=OriginalPlan(worker,clock,lambda:clock()*1_000_000,
                      lambda *_: E-Q if checkpoint_ready[0] else None)
    scope=plan.provisional_scope(pair,E)
    cap=Capture(E,clock)
    ready=Ready(wall=clock,authority=plan.current,original_store=store,effective_expiry=plan.effective_expiry)
    adapter=StrictInitialReadyAdapter(ready,clock,cap)
    dispatched=[]; inflight={}
    def submit(job):
        dispatched.append(job)
        inflight[job.request_id]=(job,None,None)
        return True
    queue=N(executor=N(capture=cap),inflight=inflight,rollover=lambda *_:True,
            poll=lambda:(),protection_due=lambda:False,submit=submit)
    scheduler=UnifiedScheduler(worker=worker,queue=queue,adapter=adapter,original_plan=plan,
         original_commit_and_decide=N(wants_multilane=lambda _:False,remaining=lambda:800),wall=clock)
    scheduler.nw_without_rpd=N(after_drained=lambda *_:'not-needed')
    data_owner=N(run=scheduler,worker=worker,store=store,
                 tap=N(current=lambda f:f is fact),minute_admission=N(cycle_headroom=lambda:True))
    optional=NativePrimaryLane(data_owner,lambda _:None)
    scope=plan.provisional_scope(pair,E)
    bot.strategy._c11_native_entry_owner=N(holds={pair:scope})
    bot.strategy.config={'candle_type_def':None}
    import pandas as pd
    latest=pd.DataFrame({'date':pd.to_datetime([E-Q],unit='ms',utc=True),'open':[100.],
                         'high':[101.],'low':[99.],'close':[100.],'volume':[150.]})
    bot.strategy.dp=N(ohlcv=lambda *_,**__:latest)

    witness=N(fact=fact,scope=scope,projection_only=False,rpd_refill=False)
    page=PrimaryMinuteJob(sym,g,E,scope.expires,E-Q,E,'a'*32)
    meter=SharedNativeBudget(clock)
    meter.set_scope(g,E)
    wire=SharedHistoryForwarder(meter,clock,start=lambda:None)
    lane=wire.lane(lambda j:optional.authority(j,witness))
    lane.receipt_authority=lambda j,at:optional.receipt_authority(j,witness,at)
    ticket=meter.try_reserve_history(page,cold_current=lane.authority)
    assert ticket is not None and meter.claim_history_send(ticket,page,cold_current=lane.authority)
    lane.tag='f'*32
    wire.waiting[lane.tag]=[lane,page,ticket,monotonic()+2,now[0]]
    optional.pending.pending[(sym,page.start,page.stop)]=(page,witness,lane)
    scheduler.isolated_history=N(primary_admission=optional)
    entered=asyncio.Event()
    release=asyncio.Event()
    order=[]
    expected=dict(symbol=sym,interval='1m',startTime=E-Q,endTime=E-1,limit=15)
    async def verified_provider(query):
        assert query==expected
        t=context.get()
        assert t.before_wire()
        t.entered=True;t.sent=clock();t.status=200;t.weight=1
        order.append('optional-provider-entered')
        if mode!='reserved-only':
            await t.response_witness(t.sent,t.sent+2)
        entered.set()
        await release.wait()
        return [[t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0'] for t in range(E-Q,E,M)]
    peer=SharedNativeAsync.__new__(SharedNativeAsync)
    peer.exchange=N(fapiPublicGetKlines=verified_provider)
    async def acknowledge(started,received):
        now[0]=received
        wire.inbound(dict(wire_started=lane.tag,wire_ms=started,headers_ms=received))
    task=asyncio.create_task(peer.page(expected,lambda:True,response_witness=acknowledge))
    try:
        await entered.wait()
        if mode=='headers-expired':
            now[0]=E+9_300
        else:
            now[0]=E+8_100
        checkpoint_ready[0]=True
        scheduler._offer_after_protection(bot)
        if mode=='headers':
            assert order==['optional-provider-entered'] and [j.symbol for j in dispatched]==[other], (
                'C11_INVERSE_OVERLAP_PHYSICAL_OPTIONAL_AND_ORIGINAL_REQUEST',[(j.tf,j.symbol) for j in dispatched])
            release.set()
            native,rows=await task
            tag=lane.tag
            assert tag and native.status==200
            wire.inbound(dict(tag=tag,status=200,rows=list(rows),used=3,wire_ms=native.sent,received=E+8_090))
            scheduler._offer_after_protection(bot)
            assert [j.symbol for j in dispatched]==[other] and optional.typed_terminal_receipt(scope,clock()), (
                'C11_INVERSE_OVERLAP_REPLY_DID_NOT_HANDOFF_WITHOUT_SECOND_WIRE',dispatched)
            approved=plan.last[(g,E,pair)][0][1]
            assert scheduler.warm.prepare_typed(scope,approved)
            quarters=scheduler.warm.frame(scope)
            assert quarters
            frame=pd.DataFrame([(b.open_ms,b.op,b.high,b.low,b.close,b.volume) for b in quarters],
                               columns=['date','open','high','low','close','volume'])
            frame['date']=pd.to_datetime(frame['date'],unit='ms',utc=True)
            callbacks=[]
            def accept():
                assert bot._c11_native_primary_handoff.resolve(pair,fact,E) is not None
                callbacks.append(E)
            assert scheduler.warm.publish(approved,lambda:frame,accept)[0]=='ORIGINAL_NATIVE_CALLBACK'
            assert scheduler.warm.publish(approved,lambda:frame,accept)[0]=='HOLD_ALREADY_DRAINED'
            assert len(meter.sent)==1 and callbacks==[E]
        else:
            assert {j.symbol for j in dispatched}=={sym,other} and len(dispatched)==2, (
                'C11_INVERSE_OVERLAP_HELD_MERE_RESERVATION_OR_EXPIRED',mode,dispatched)
    finally:
        release.set()
        await task
        store.db.close()

for criterion in ('headers','reserved-only','headers-expired'):
    asyncio.run(race(criterion))
print('C11_INVERSE_TERMINAL_REAL_HEADER_WITNESS_ONE_WIRE_ONLY')
