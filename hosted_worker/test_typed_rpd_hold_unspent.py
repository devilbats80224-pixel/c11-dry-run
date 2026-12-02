"""An early typed public receipt may commit data before RPD state is ready."""
from types import SimpleNamespace as N
from pandas import DataFrame,to_datetime
from causal_bars import CausalBars,ClosedBar,MINUTE,FIVE,QUARTER
from coordinator import Scope,Receipt
from native_entry_owner import NativeEntryOwner
from primary_only_route import PrimaryMinuteJob
from typed_terminal_receipt import received_terminal
from unified_owner import UnifiedScheduler
from warm_release_binding import WarmReleaseBinding

def run_case(original_receipt, *, expired=False):
    E=1795824900000
    sym='FIXTUREUSDT'
    pair='FIXTURE/USDT:USDT'
    generation=11809
    s=Scope(pair,sym,generation,E,E+46_500)
    now=[E+11_800]
    store=CausalBars(':memory:')
    origin=E-402*QUARTER
    terminal=E-QUARTER
    def candles(a,b,width,v):
        return tuple(ClosedBar(t,t+width,1.,1.01,.99,px,v,v) for t in range(a,b,width)
                     for px in (1.+((t-origin)//QUARTER%13-6)*.001 if t<terminal else 1.,))
    prefix5=candles(origin,terminal,FIVE,5.)
    prefix15=candles(origin,terminal,QUARTER,15.)
    minutes=candles(terminal,E,MINUTE,1.)
    fives=candles(terminal,E,FIVE,5.)
    quarter=candles(terminal,E,QUARTER,15.)
    job=PrimaryMinuteJob(sym,generation,E,s.expires,terminal,E,'a'*32)
    bucket=lambda rows:tuple((r.open_ms,str(r.op),str(r.high),str(r.low),str(r.close),str(r.volume),
                          r.open_ms+MINUTE-1,str(r.quote),0,'0','0','0') for r in rows)
    token=N(ticket=job.ticket)
    tape=bucket(minutes)
    typed=received_terminal(job,token,dict(status=200,wire_ms=E+2700,received=E+2900,
        rows=list(map(list,tape))),E+2650,now[0],lambda p:p is token)
    qrows=prefix15[-259:]+quarter
    def material_frame(bars):
        return DataFrame([(to_datetime(b.open_ms,unit='ms',utc=True),*b.payload()[:5]) for b in bars],
                           columns=('date','open','high','low','close','volume'))
    frame=material_frame(qrows)
    ready=N(store=store,effective_expiry=lambda scope,_:scope.expires,
            authority=lambda scope,_:scope is s,latency_budget=1)
    candidate=N(pair=pair,symbol=sym,generation=generation)
    bot=N(config={'dry_run':True},_owned_revisit_reconciled=True,
          _owned_revisit_protection_completed=True,native_paper_exchange=lambda:True)
    sc=object.__new__(UnifiedScheduler)
    from threading import get_ident
    sc.thread=get_ident()
    sc.closed=False
    sc.wall=lambda:now[0]
    sc.marker=(generation,E)
    sc.covers={}
    sc.first_gate=None
    sc.commit_and_decide=N(remaining=lambda:100, wants_multilane=lambda *_:False)
    sc.plan=N(current=lambda scope,_now:scope is s and _now<s.expires,
              accepted_candidate=lambda scope:candidate if scope is s else None,
              last={})
    sc.worker=N(freqtrade=bot)
    sc.adapter=N(ready=ready,_proven={})
    sc.diagnostic=None
    sc.typed_warm_terminal=lambda scope,t:typed if scope is s and typed.matches(job,s,t) else None
    sc.typed_warm_planned_scope=lambda p,e:s
    sc.warm=WarmReleaseBinding(sc)
    sc.warm.selected.add(s)
    sc.warm.prefix[s]=(prefix5[-3:],prefix15[-259:])
    store.record(sym,QUARTER,prefix15)
    owner=NativeEntryOwner(trusted_owner_input=sc.consume_ready_only,record=lambda *_:None,
        provisional=lambda *_:s,revisit_ready=sc.revisit_ready,
        revisit_frame=sc.original_revisit_frame,revisit_frame_current=sc.revisit_frame_current,
        discard_revisit_frame=sc.discard_revisit_frame,
        requires_staged_revisit_frame=sc.requires_staged_revisit_frame)
    owner.holds[pair]=s
    calls=[]
    strategy=N(timeframe='15m',config={'dry_run':True,'candle_type_def':'futures'},
        dp=N(ohlcv=lambda *_,**__:frame),primary_inputs=lambda *_:'native')
    assert owner.one_public_revisit(strategy,pair), 'C11_FIXTURE_TYPED_ADOPTION_FAILED'
    staged=owner.take_revisit_frame(frame,{'pair':pair})
    assert staged is not None
    # Data is durable, but there is genuinely no segment/derived RPD yet.
    def original(df,_):
        if strategy.primary_inputs(pair)=='native':
            assert bot._c11_native_primary_handoff.resolve(pair,candidate,E) is not None
            calls.append('strategy')
        return df
    owner.advise(strategy,original,staged,{'pair':pair})
    owner.reset_revisit_frame()
    assert not calls
    assert owner.holds.get(pair) is s and (pair,E) not in owner.spent,     'C11_TYPED_RPD_PENDING_CONSUMED_UNJUDGED_CANDIDATE'
    now[0]=E+15_000
    assert not owner.one_public_revisit(strategy,pair), 'C11_SAME_FAILED_TYPED_RECEIPT_REPLAYED'
    # In both cases the durable original prerequisite becomes available later.
    from c11_primary_decision_seam_v1.rpd5_producer import SegmentStart
    store.set_segment(SegmentStart(sym,origin,origin))
    store.record(sym,FIVE,prefix5)
    for _ in range(3):
        store.rpd_progress(sym,terminal,now[0])
    now[0]=E+21_600
    if original_receipt:
        from coordinator import Ticket
        task=Ticket('original-proof',s,'1m',E+16_000,15)
        original_source=Receipt(task,E+16_586,tape,'b'*64)
        sc.covers[(sym,MINUTE,terminal,E,15)]=s
        sc.adapter._proven[task.request_id]=original_source
        sc.tickets={(sym,MINUTE,terminal,E,15):task.request_id}
        sc.queue=N(accept_completed_original_scope=lambda *_:None)
        sc.adapter.normalize_native_minute=lambda scope,row,**kw: (
            __import__('native_minute_projection').project(E,row.raw,row.received_ms,now[0],
                    kw['prefix_five'],kw['prefix_quarter']) if row is original_source else None)
    else:
        assert not sc.covers and not sc.adapter._proven
        assert store.rpd_sample(sym,terminal,now[0]) is not None
    if expired:
        now[0]=s.expires
        sc.plan.confirmed_readable_scope=lambda *_:None
        sc.plan.provisional_scope=lambda *_:None
        assert not owner.one_public_revisit(strategy,pair), 'C11_RETAINED_RPD_RETRY_EXTENDED_EXPIRED_SCOPE'
        assert not calls
        return
    assert owner.one_public_revisit(strategy,pair), ('C11_ORIGINAL_RECEIPT_COULD_NOT_REVISIT_UNJUDGED_CANDIDATE' if original_receipt
        else 'C11_RETAINED_TYPED_RECEIPT_NOT_RECONSIDERED_AFTER_RPD_PREFIX_READY')
    staged=owner.take_revisit_frame(frame,{'pair':pair})
    assert staged is not None
    owner.advise(strategy,original,staged,{'pair':pair})
    owner.reset_revisit_frame()
    assert calls==['strategy']
    assert not owner.one_public_revisit(strategy,pair)

run_case(True)
run_case(False)
run_case(False,expired=True)
print('C11_ORIGINAL_AND_RETAINED_RECEIPTS_RETRY_TYPED_RPD_HOLD_ONCE_WITHOUT_EXTRA_WIRE')
