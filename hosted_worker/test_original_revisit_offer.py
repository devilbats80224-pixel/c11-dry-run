"""An admitted same-close candidate must not lose its original warm offer."""
from decimal import Decimal
from types import SimpleNamespace

from compiled_candidate_factory import OriginalPlan

END=1795773600000
PAIR="EXAMPLE/USDT:USDT"
FIVE=300_000


def check(mode):
    now=[END+4_000]
    cursor=[END-6*FIVE]
    row=SimpleNamespace(pair=PAIR,symbol="EXAMPLEUSDT",generation=2,
        expires_ns=(END+27_000)*1_000_000,rank=1,ratio=Decimal(".25"),received_at=1)
    bot=SimpleNamespace(feed=SimpleNamespace(latest_owner_observation=(row,)),
                        observed_ranked=lambda r: r is row)
    plan=OriginalPlan(SimpleNamespace(freqtrade=bot),lambda:now[0],lambda:now[0]*1_000_000,
                      lambda *args:cursor[0])
    warm_selected=[]
    def select(s,start):
        warm_selected.append((s,start))
        return mode!="not-ready"
    plan.warm_prepare=select
    observed=plan.provisional_scope(PAIR,END)
    assert observed is not None
    getattr(plan,"remember_original_warm_offer",lambda _scope:None)(observed)
    cursor[0]=END if mode!="absent-state" else None
    now[0]+=250
    if mode=="source-changed":
        row.received_at+=1
    if mode=="generation-changed":
        row.generation+=1
    if mode=="expired":
        now[0]=END+28_000
    result=plan(bot)
    if mode=="ready":
        assert result is not None and len(result[2])==1, "original strategy warm offer lost after recovery"
        task,scope,_=result[2][0]
        assert task.tf=="1m"
        assert scope==observed
        assert [(s,start) for s,start in warm_selected]==[(observed,END-6*FIVE)]
    else:
        assert result is None or not result[2],mode
    if mode in ("source-changed","generation-changed","expired","absent-state"):
        assert not warm_selected


def completed_input_uses_fresh_same_close_rank_after_old_expiry():
    # The 11:00 shape: the older scope has only 11.949 s from E.
    # This fixture deliberately lets a slower refill finish after E+60.
    now=[END+4000]
    old=SimpleNamespace(pair=PAIR,symbol="EXAMPLEUSDT",generation=2,
        expires_ns=(END+11949)*1_000_000,rank=1,ratio=Decimal(".25"),received_at=1)
    feed=SimpleNamespace(latest_owner_observation=(old,))
    bot=SimpleNamespace(feed=feed,observed_ranked=lambda r:r in feed.latest_owner_observation)
    plan=OriginalPlan(SimpleNamespace(freqtrade=bot),lambda:now[0],lambda:now[0]*1_000_000,
                      lambda *args:END)
    expired=plan.provisional_scope(PAIR,END)
    assert expired is not None and expired.expires==END+11949
    ready_ms=END+68000
    # This interface must be driven by verified, complete canonical input,
    # not by minute receipt alone or a candidate's claimed readiness clock.
    plan.verified_readiness_at=lambda row,e,at: ready_ms if (
        row.symbol==old.symbol and e==END and at>=ready_ms) else None
    now[0]=END+69000
    assert plan.provisional_scope(PAIR,END) is None
    fresh=SimpleNamespace(pair=PAIR,symbol=old.symbol,generation=3,
        expires_ns=(END+125000)*1_000_000,rank=1,ratio=Decimal(".25"),received_at=2)
    feed.latest_owner_observation=(fresh,)
    scope=plan.provisional_scope(PAIR,END)
    assert scope is not None, 'C11_CLOSE_CLOCK_DISCARDS_NEWLY_READABLE_FRESH_CANDIDATE'
    assert (scope.generation,scope.end,scope.expires)==(3,END,END+125000)
    assert plan.current(scope,now[0]) and not plan.current(expired,now[0])
    assert plan(bot)==(3,END,()), "C11_READY_ONLY_SCOPE_REPEATED_MARKET_REQUESTS"
    now[0]=END+100000
    newer=SimpleNamespace(pair=PAIR,symbol=old.symbol,generation=4,
        expires_ns=(END+150000)*1_000_000,rank=1,ratio=Decimal(".25"),received_at=3)
    feed.latest_owner_observation=(newer,)
    scope=plan.provisional_scope(PAIR,END)
    assert scope is not None and (scope.generation,scope.expires)==(4,ready_ms+60000)
    now[0]=ready_ms+60000
    assert plan.provisional_scope(PAIR,END) is None
    assert not plan.current(scope,now[0])
    print("C11_READY_CLOCK_REQUIRES_FRESH_SAME_CLOSE_CANDIDATE")


def ready_decision_does_not_inherit_the_same_generation_wire_cap():
    now=[END+55_000]
    row=SimpleNamespace(pair=PAIR,symbol="EXAMPLEUSDT",generation=7,
        expires_ns=(END+110_000)*1_000_000,rank=1,ratio=Decimal(".25"),received_at=1)
    bot=SimpleNamespace(feed=SimpleNamespace(latest_owner_observation=(row,)),
                        observed_ranked=lambda r:r is row)
    plan=OriginalPlan(SimpleNamespace(freqtrade=bot),lambda:now[0],lambda:now[0]*1_000_000,
                      lambda *args:END-6*FIVE)
    first=plan.provisional_scope(PAIR,END)
    assert first is not None and first.expires==END+60_000
    offered=plan(bot)
    assert offered and offered[:2]==(7,END) and len(offered[2])==3
    from dedicated_queue import Job
    old_task,old_scope,request_id=offered[2][0]
    native_task=Job(request_id,old_scope.symbol,old_scope.generation,old_scope.end,
                    old_scope.expires,old_task.tf,2,old_task,request_id)
    assert plan.transport_still_due(native_task,now[0])
    now[0]=END+68_000
    plan.verified_readiness_at=lambda candidate,e,at: END+68_000 if (
        candidate is row and e==END and at>=END+68_000) else None
    current=plan.provisional_scope(PAIR,END)
    assert current is not None, "C11_FRESH_SAME_GENERATION_REUSES_EXPIRED_WIRE_CAP"
    assert current.generation==first.generation and current.expires==END+110_000
    assert plan.current(current,now[0]) and not plan.current(first,now[0])
    assert not plan.transport_still_due(native_task,now[0])
    assert plan(bot)==(7,END,()), "C11_FRESH_READY_REOPENED_WIRE"
    assert plan.provisional_scope(PAIR,END)==current
    print("C11_READY_SCOPE_SEPARATES_SAME_GENERATION_WIRE_CAP")


if __name__ == "__main__":
    for case in ("ready","not-ready","source-changed","generation-changed","expired","absent-state"):
        check(case)
    print("C11_ORIGINAL_SAME_SCOPE_WARM_OFFER_SURVIVES_RECOVERY")
    completed_input_uses_fresh_same_close_rank_after_old_expiry()
    ready_decision_does_not_inherit_the_same_generation_wire_cap()


def readable_decision_ignores_old_same_generation_scope_before_close_plus_60():
    now = [END + 3_271]
    row = SimpleNamespace(pair=PAIR, symbol="EXAMPLEUSDT", generation=8,
        expires_ns=(END + 4_201)*1_000_000, rank=1, ratio=Decimal(".25"),
        received_at=1, classification_seen_ns=1)
    feed = SimpleNamespace(latest_owner_observation=(row,))
    bot = SimpleNamespace(feed=feed, observed_ranked=lambda x: x is row)
    plan = OriginalPlan(SimpleNamespace(freqtrade=bot),lambda:now[0],lambda:now[0]*1_000_000,
                        lambda *_:END-6*FIVE)
    old = plan.provisional_scope(PAIR,END)
    offered = plan(bot)
    assert old is not None and offered and offered[2]
    # The provider is still live but the first, shortened wire scope expired.
    row.expires_ns = (END+61_456)*1_000_000
    row.classification_seen_ns = 2
    now[0] = END + 7_797
    ready_scope = getattr(plan,"confirmed_readable_scope",plan.provisional_scope)
    assert ready_scope(PAIR,END) is None, "A read attempt cannot claim readiness"
    ready_ms = END + 7_750
    plan.verified_readiness_at = lambda r,e,at:ready_ms if r is row and e==END and at>=ready_ms else None
    current = ready_scope(PAIR,END)
    assert current is not None, "C11_READABLE_DECISION_INHERITS_EXPIRED_PRE_WARM_SCOPE"
    assert (current.generation,current.end,current.expires)==(8,END,END+61_456)
    assert not plan.current(old,now[0])
    assert plan.current_readable_scope(current,now[0])
    assert not plan(bot)[2], "A post-ready decision cannot reopen old wire work"
    row.generation = 9
    row.expires_ns = (END+121_468)*1_000_000
    row.received_at = 2
    now[0] = END + 63_000
    current = ready_scope(PAIR,END)
    assert current is not None and current.expires==ready_ms+60_000
    now[0] = ready_ms+60_000
    assert ready_scope(PAIR,END) is None and not plan.current_readable_scope(current,now[0])
    print("C11_READABLE_DECISION_CLOCK_DOES_NOT_INHERIT_PRE_WARM_SCOPE")


if __name__ == "__main__":
    readable_decision_ignores_old_same_generation_scope_before_close_plus_60()


def completed_checkpoint_reuses_same_close_saved_anchor():
    """Warmup may advance before the first original plan on this close."""
    from unittest.mock import patch
    from causal_bars import CausalBars, ClosedBar, SegmentStart
    from c11_paper_exchange import C11PaperExchange
    from installed_build_inputs import installed_build_inputs
    from rpd_checkpoint import RpdState

    end=END
    start=end-3*FIVE
    listing=end-450*FIVE
    clock=end+12_000
    row=SimpleNamespace(pair=PAIR,symbol="EXAMPLEUSDT",generation=21,
        expires_ns=(end+38_000)*1_000_000,rank=1,ratio=Decimal(".25"),received_at=1)
    store=CausalBars(':memory:')
    exchange=object.__new__(C11PaperExchange)
    exchange.close=lambda:None
    exchange._markets={PAIR:dict(id=row.symbol,symbol=PAIR,active=True,swap=True,linear=True,
                                 quote='USDT',settle='USDT',info={'onboardDate':listing})}
    bot=SimpleNamespace(exchange=exchange, config={"dry_run":True}, native_paper_exchange=lambda:True, policy=SimpleNamespace(bars=store),
        feed=SimpleNamespace(latest_owner_observation=(row,)),observed_ranked=lambda r:r is row)
    worker=SimpleNamespace(freqtrade=bot)
    proof=SegmentStart(row.symbol,listing,listing)
    store.set_segment(proof)
    state=RpdState.start(proof)
    for t in range(listing,start,FIVE):
        state.advance(ClosedBar(t,t+FIVE,100,102,99,101,10,1000),t+FIVE)
    with store.db:
        store.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(row.symbol,state.pack()))
    terminal=tuple(ClosedBar(t,clock-2500,100,102,99,101,10,1000) for t in range(start,end,FIVE))
    store.record(row.symbol,FIVE,terminal)
    assert store.rpd_progress(row.symbol,end,clock-2000).next_open==end
    assert store.db.execute(
        'SELECT count(*) FROM rpd_quarter_anchor WHERE symbol=? AND clock=?',(row.symbol,start)).fetchone()==(1,)
    inputs=installed_build_inputs(worker,native_entry_deadline_ns=lambda:clock*1_000_000,record=lambda *_:None)
    with patch('installed_build_inputs.time_ns',lambda:clock*1_000_000):
        assert inputs.original_checkpoint_cursor(bot,row,end)==end
        assert inputs.recover_terminal_anchor(bot,row,end)==start, (
            'C11_WARMUP_PREEMPTED_ORIGINAL_PLAN expected=verified_preterminal_anchor actual=terminal_cursor')
        planner=OriginalPlan(worker,lambda:clock,lambda:clock*1_000_000,inputs.original_checkpoint_cursor)
        planner.recover_terminal_anchor=inputs.recover_terminal_anchor
        planner.warm_prepare=lambda scope,observed: observed==start
        original=planner(bot)
        assert original is not None and len(original[2])==1 and original[2][0][0].tf=='1m'
        row.generation+=1
        assert not planner(bot)[2], 'C11_SAME_CLOSE_RECOVERY_MUST_NOT_RESEND_AFTER_NEW_GENERATION'
        already_ready=OriginalPlan(worker,lambda:clock,lambda:clock*1_000_000,inputs.original_checkpoint_cursor)
        already_ready.recover_terminal_anchor=inputs.recover_terminal_anchor
        already_ready.verified_readiness_at=lambda *_:clock
        already_ready.warm_prepare=lambda scope,observed: observed==start
        assert not already_ready(bot)[2], 'C11_SAME_CLOSE_READABLE_ROUTE_MUST_NOT_RESEND'
        with store.db:
            store.db.execute('DELETE FROM rpd_quarter_anchor WHERE symbol=?',(row.symbol,))
        assert inputs.recover_terminal_anchor(bot,row,end)==end, 'C11_MISSING_ANCHOR_MUST_NOT_INVENT_STATE'
    store.db.close()
    print('C11_SAME_CLOSE_COMPLETED_CHECKPOINT_AUTHENTIC_ANCHOR')


if __name__ == "__main__":
    completed_checkpoint_reuses_same_close_saved_anchor()
