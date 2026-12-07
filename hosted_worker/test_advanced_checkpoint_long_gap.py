"""Continuous certainty, not old calendar age, distinguishes reusable state."""
from types import SimpleNamespace as N
from unittest.mock import patch
import json

from atr_er_checkpoint import AtrErCheckpoint
from atr_er_state import REQUIRED_QUARTERS
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars,ClosedBar,FIVE,MINUTE,QUARTER,SegmentStart
from rpd_checkpoint import RpdState


def main(*, peer_held=False):
    end=1795773600000
    cutoff=end-QUARTER
    earliest=cutoff-REQUIRED_QUARTERS*QUARTER
    listing=1577836800000
    symbol='ADVANCEDUSDT'
    fact=N(symbol=symbol,pair='ADVANCED/USDT:USDT',origin=listing,boundary=end,generation=11)
    store=CausalBars(':memory:')
    AtrErCheckpoint(store)
    old=SegmentStart(symbol,listing,listing)
    store.set_segment(old)
    prior=RpdState.start(old)
    # Not a placeholder: the original recurrence actually processed
    # authentic-shaped earlier closed bars. Nothing authentic connects it
    # to the current retained lookback.
    for i in range(300):
        t=listing+i*FIVE
        prior.advance(ClosedBar(t,t+FIVE,100,101,99,100,10,1000),t+FIVE)
    assert prior.next_open>listing
    with store.db:
        store.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(symbol,prior.pack()))
    store.record(symbol,MINUTE,tuple(ClosedBar(t,t+MINUTE,100,101,99,100,10,1000)
                 for t in range(earliest,cutoff,MINUTE)))
    assert not store.range(symbol,FIVE,prior.next_open,prior.next_open+FIVE,end+100)
    def not_listing(*_):
        raise AssertionError('C11_ADVANCED_STATE_TRIED_TO_REPLAY_FROM_LISTING')
    lane=AutoColdAdmission(lambda:end+100,not_listing)
    owner=N(store=store,check_store=lambda:None,tap=N(current=lambda x:x is fact),
            cold_delivery_window=lambda:True,cold_delivery_allows=lambda x:x is fact,
            advanced_bootstrap_allowed=lambda x:x is fact)
    if peer_held:
        from freqtrade.persistence import Trade
        from prepared_owner_history import BoundOwnerHistory
        # Production authority, not a test-provided allow decision. Other
        # symbols are held through installation; this symbol is not.
        peer_symbol='FOGOUSDT'
        peer_trade=N(pair='FOGO/USDT:USDT')
        peer_prior=SegmentStart(peer_symbol,listing,listing)
        store.set_segment(peer_prior)
        peer_rpd=RpdState.start(peer_prior).pack()
        with store.db:
            store.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(peer_symbol,peer_rpd))
        bot=N(_owned_revisit_no_positions=False,_owned_revisit_reconciled=True,
              _owned_revisit_protection_completed=True,config={'dry_run':True},
              entry_journal=N(ready=True,active={peer_symbol:(0,1)},slots=N(pending=None)))
        owner.worker=N(freqtrade=bot)
        def production_authority(candidate):
            with patch.object(Trade,'get_open_trades',return_value=[peer_trade]):
                return BoundOwnerHistory.advanced_bootstrap_allowed(owner,candidate)
        owner.advanced_bootstrap_allowed=production_authority
    try:
        lane.offer_existing(owner,fact)
        slot=lane.pending.get(symbol)
        assert slot is not None and slot.retained is not None, 'C11_ADVANCED_OLD_GAP_IGNORED_RECENT_NATIVE_WINDOW'
        assert store.segment(symbol)==old
        lane.tick(owner,prepare_only=True)
        _,prefix=lane.active[2].result(timeout=25)
        assert (prefix.rpd.origin,prefix.rpd.next_open)==(earliest,cutoff)
        lane.tick(owner,ready_only=True)
        proof=store.contract_segment(symbol,listing,end+100)
        assert proof is not None and proof.open_ms==earliest
        gap,raw,digest=store.db.execute(
            'SELECT first_missing_5m,previous_state,previous_sha FROM retained_bootstrap_advanced_prior WHERE symbol=?',
            (symbol,)).fetchone()
        from hashlib import sha256
        assert gap==prior.next_open and sha256(raw.encode()).hexdigest()==digest
        assert json.loads(raw)['rpd']==prior.pack()
        raw_minutes=store.range(symbol,MINUTE,earliest,cutoff,end+100)
        assert len(raw_minutes)==(cutoff-earliest)//MINUTE and raw_minutes[0].received_ms==earliest+MINUTE
        if peer_held:
            assert store.segment(peer_symbol)==peer_prior
            assert store.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',(peer_symbol,)).fetchone()==(peer_rpd,)
            assert bot.entry_journal.active=={peer_symbol:(0,1)} and bot.entry_journal.slots.pending is None
            print('C11_PACKAGED_ADVANCED_RETAINED_PEER_HOLDING_INSTALLED_AND_PRESERVED')
    finally:
        lane.close()
        store.db.close()
    print('C11_ADVANCED_LONG_GAP_PREFERS_VERIFIED_RECENT_BOOTSTRAP')


def retained_data_crosses_original_publication_rotation(case):
    """Incident-shaped stale checkpoint in two modeled publication generations.

    The MANTRA timing and missing-page geometry are measured; prices, ranks,
    generations and unrelated holdings are fabricated. No live capture is
    exported, and no case executes a real order or makes a live request.
    """
    from dataclasses import replace
    from freqtrade.persistence import Trade
    from prepared_owner_history import BoundOwnerHistory
    from cold_archive_binding import ColdSourceAdmission
    from compiled_candidate_factory import OriginalPlan
    from installed_build_inputs import installed_build_inputs
    from warm_release_binding import WarmReleaseBinding
    from decimal import Decimal
    from c11_paper_exchange import C11PaperExchange

    assert case in ('BLESS','MANTRA','OPG','OPG_DEFAULT')
    opg=case.startswith('OPG')
    with_review=case=='OPG'
    # Both cases use the packaged repair with distinct sharing geometry. The
    # second case exercises full scheduler rebind from the expired old scope.
    mantra=case!='BLESS'
    end=1796074200000 if mantra else 1796062500000
    cutoff=end-QUARTER
    start=cutoff-REQUIRED_QUARTERS*QUARTER
    listing=1772611200000 if mantra else 1758619800000
    old_observed=1795662596728 if mantra else 1795579286270
    symbol='OPGUSDT' if opg else case+'USDT'
    if opg:
        # Synthetic candles and ranks: no account records or orders.
        expiry=end-48*QUARTER
    pair=symbol[:-4]+'/USDT:USDT'
    first_gen,second_gen=(710,711) if mantra else (9850,9851)
    lease=26_560 if mantra else 25_263
    prepare_at=21_459 if mantra else 21_427
    expiry_seen=26_693 if mantra else 26_247
    renewal_at=31_465 if mantra else expiry_seen
    old=N(symbol=symbol,pair=pair,origin=listing,boundary=end,generation=first_gen,expires=end+lease)
    fresh=N(symbol=symbol,pair=pair,origin=listing,boundary=end,generation=second_gen,expires=end+60_000)
    peers=('PEERONE','PEERTWO') if mantra else ('COAI',)
    peer_symbols={token+'USDT':(i,1) for i,token in enumerate(peers)}
    trades=[N(pair=token+'/USDT:USDT') for token in peers]
    clock=[end+prepare_at]
    code='C11_'+case+'_'

    current=[old]
    store=CausalBars(':memory:')
    AtrErCheckpoint(store)
    advanced=SegmentStart(symbol,listing,old_observed)
    store.set_segment(advanced)
    checkpoint=RpdState.start(SegmentStart(symbol,listing,listing))
    for i in range(499):
        t=listing+i*FIVE
        checkpoint.advance(ClosedBar(t,t+FIVE,100,101,99,100,10,1000),t+FIVE)
    checkpoint=replace(checkpoint,observed=old_observed)
    assert checkpoint.next_open==(1772760900000 if mantra else 1758769500000)
    with store.db:
        store.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(symbol,checkpoint.pack()))
    def replay_bar(t):
        # Vary price enough to make the original oscillator defined. A fully
        # flat fixture yields UNKNOWN, not a valid no-signal callback case.
        close=100+(((t-end+1796062500000)//QUARTER)%23)
        if not mantra:
            received=end+11_593 if t>=cutoff else end+11_754
        elif t>=cutoff:
            received=end+12_028
        elif t>=cutoff-QUARTER:
            received=end+12_030
        else:
            received=t+MINUTE
        return ClosedBar(t,received,close,close+1,close-1,close,10,10*close)
    raw=tuple(map(replay_bar,range(start,end,MINUTE)))
    if mantra:
        # The two accepted HTTP 200 body shapes are modeled here at their
        # durable seam, not replayed as literal captured OHLCV or live orders.
        store.record(symbol,MINUTE,raw[:-30])
        assert store.range(symbol,MINUTE,start,cutoff,end)==(), code+'INCOMPLETE_PREFIX_ABSENT'
        count,=store.db.execute('SELECT count(*) FROM candle WHERE symbol=? AND width=?',
                                (symbol,MINUTE)).fetchone()
        assert count==6000, (code+'INITIAL_PREFIX_GEOMETRY',count)
        for page,receipt_at in ((raw[-15:],12_028),(raw[-30:-15],12_030)):
            assert len(page)==15 and all(r.received_ms==end+receipt_at for r in page)
            store.record(symbol,MINUTE,page)
        assert len(store.range(symbol,MINUTE,start,cutoff,end+16_465))==6015, (
            code+'RETAINED_PREFIX_NOT_DURABLE_AT_OBSERVED_TIME')
        assert store.range(symbol,MINUTE,cutoff,end,end+16_465)==raw[-15:]
    else:
        store.record(symbol,MINUTE,raw)
    def active(f):
        return f is current[0] and clock[0]<f.expires
    bot=N(_owned_revisit_no_positions=False,_owned_revisit_reconciled=True,
          _owned_revisit_protection_completed=True,config={'dry_run':True},
          entry_journal=N(ready=True,active=dict(peer_symbols),slots=N(pending=None)))
    owner=N(store=store,check_store=lambda:None,tap=N(current=active),
            cold_delivery_window=lambda:True,cold_delivery_allows=active,worker=N(freqtrade=bot))
    owner.advanced_bootstrap_allowed=lambda f:BoundOwnerHistory.advanced_bootstrap_allowed(owner,f)
    if opg:
        from reviewed_opg_selector import OpgSelector
        source=N(prior=N(symbol=symbol,origin=listing),manifest={
            'reviewed_available_ms':expiry-QUARTER,'use_until_ms':expiry})
        selector=OpgSelector(source,bot,None,store,None,lambda:clock[0],lambda *_:False)
        owner.opg_recovery=N(selector=selector) if with_review else None
        owner.run=N(wall=lambda:clock[0])
        owner.opg_ordinary_retained_history=lambda f:BoundOwnerHistory.opg_ordinary_retained_history(owner,f)
        assert selector.claims(N(symbol=symbol,pair=pair,end=end)),code+'LEGACY_NO_TRUSTED_REPLACEMENT'
    admission=ColdSourceAdmission({},lambda:clock[0],
        discover_unseeded=opg,recent_minute_bootstrap=opg)
    def unexpected_network(*_):
        raise AssertionError(code+'READY_CANDIDATE_UNEXPECTED_PUBLIC_REFETCH')
    lane=admission.public
    lane.prepare=unexpected_network
    bot.native_paper_exchange=lambda:True
    bot.exchange=object.__new__(C11PaperExchange)
    bot.exchange.close=lambda:None  # No exchange transport or event loop was constructed.
    bot.exchange._markets={pair:dict(id=symbol,symbol=pair,active=True,swap=True,linear=True,
                              quote='USDT',settle='USDT',info={'onboardDate':listing})}
    bot.policy=N(bars=store)
    bot.feed=N(latest_owner_observation=())
    bot.observed_ranked=lambda row: row in bot.feed.latest_owner_observation
    def ranked(f):
        return N(symbol=f.symbol,pair=f.pair,generation=f.generation,rank=1,
                 ratio=Decimal('.21'),received_at=f.generation,expires_ns=f.expires*1_000_000)
    worker=owner.worker
    production=installed_build_inputs(worker,native_entry_deadline_ns=lambda:fresh.expires*1_000_000,
                                      record=lambda *_:None)
    plan=OriginalPlan(worker,lambda:clock[0],lambda:clock[0]*1_000_000,
                      production.original_checkpoint_cursor)
    from adapter import StrictInitialReadyAdapter
    from capture import Capture
    from coordinator import Ready
    capture=Capture(end,plan.wall)
    ready=Ready(wall=plan.wall,authority=plan.current,original_store=store)
    adapter=StrictInitialReadyAdapter(ready,plan.wall,capture)
    sc=N(worker=worker,wall=plan.wall,plan=plan,
          commit_and_decide=N(wants_multilane=selector.claims if with_review else (lambda _:False),
                              multilane_prepare=selector if with_review else None,remaining=lambda:1_000),adapter=adapter)
    warm=WarmReleaseBinding(sc)
    plan.warm_prepare=warm.eligible
    plan.warm_minute_span=warm.minute_span
    plan.warm_keep_legacy=sc.commit_and_decide.wants_multilane
    try:
        with patch('installed_build_inputs.time_ns',lambda:clock[0]*1_000_000):
            bot.feed.latest_owner_observation=(ranked(old),)
            old_scope=plan.provisional_scope(pair,end)
            assert old_scope is not None and old_scope.expires==end+lease
            assert plan(bot)==(first_gen,end,()), code+'OLD_RPD_INCORRECTLY_OFFERED_NATIVE_PLAN'
        if with_review:
            # Old review and a fresh candidate missing a minute must both stay
            # fenced. The latter is safe to retry when new evidence arrives.
            assert not owner.opg_ordinary_retained_history(N(**{**vars(old),'boundary':expiry}))
            absent=start+MINUTE
            with store.db:
                store.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms=?',
                                 (symbol,MINUTE,absent))
            assert admission.offer_existing(owner,old)=='AUTO_OPG_WAITING_FOR_RETAINED_MINUTES'
            assert symbol not in lane.pending and selector.claims(N(symbol=symbol,pair=pair,end=end))
            store.record(symbol,MINUTE,(replay_bar(absent),))
        if opg and not with_review:
            from native_minute_admission_loop import MinuteAdmissionLoop
            owner.cold_prefix=admission
            native_minutes=MinuteAdmissionLoop(owner,unexpected_network)
            assert native_minutes.blank_bootstrap(old), code+'STALE_STATE_NOT_ELIGIBLE'
            native_minutes.enroll_cold((old,))
            slot=lane.pending.get(symbol)
            decision=slot.status if slot is not None else 'NOT_QUEUED'
            native_minutes.close()
        else:
            decision=admission.offer_existing(owner,old)
        assert decision=='AUTO_RETAINED_MINUTES_QUEUED', code+'RETAINED_DATA_NOT_QUEUED'
        admission.tick(owner,prepare_only=True)
        assert lane.active is not None
        _,prefix=lane.active[2].result(timeout=25)
        assert prefix.rpd.next_open==cutoff
        clock[0]=end+expiry_seen
        with patch.object(Trade,'get_open_trades',return_value=trades):
            assert admission.tick(owner,ready_only=True) is False, code+'EXPIRED_GENERATION_INSTALLED'
            assert store.segment(symbol)==advanced and not plan.current(old_scope,clock[0])
            if mantra:
                from threading import get_ident
                from unified_owner import UnifiedScheduler
                sc.thread=get_ident()
                sc.closed=False
                sc._owner=lambda:UnifiedScheduler._owner(sc)
                sc.warm=warm
                transitions=[]
                sc._transition=lambda proof,reason:transitions.append((proof.generation,reason))
                sc.revisit_ready=lambda *a:UnifiedScheduler.revisit_ready(sc,*a)
                sc.marker=(first_gen,end)
                sc.covers={}
                assert sc.revisit_ready(old_scope,pair,end) is False
                assert transitions==[(first_gen,'REVISIT_ORIGINAL_LEASE_EXPIRED')], (
                    code+'EXPIRED_GENERATION_DISPATCHED',transitions)
            clock[0]=end+renewal_at
            current[0]=fresh
            admission.refresh_delivery_facts(owner,(fresh,))
            assert lane.pending[symbol].fact is fresh
            assert admission.tick(owner,ready_only=True) is True, (
                code+'OLD_RPD_PEER_WINDOW_NO_INSTALL expected=fresh_generation_install')
        proof=store.contract_segment(symbol,listing,clock[0])
        assert proof is not None and proof.open_ms==start, (
            code+'OLD_RPD_PEER_WINDOW_NO_INSTALL actual=no_retained_contract')
        if opg:
            assert not selector.claims(N(symbol=symbol,pair=pair,end=end)),code+'FRESH_CANONICAL_ROUTE_STILL_CLAIMED'
            assert selector.claims(N(symbol=symbol,pair=pair,end=expiry)),code+'RETIRED_SCOPE_REVIVED'
        assert store.db.execute('SELECT count(*) FROM atr_er_checkpoint WHERE symbol=?',(symbol,)).fetchone()==(2,)
        assert store.db.execute(
            'SELECT first_missing_5m FROM retained_bootstrap_advanced_prior WHERE symbol=?',(symbol,)
        ).fetchone()==(checkpoint.next_open,)
        assert store.range(symbol,MINUTE,cutoff,end,clock[0])==raw[-15:]
        assert bot.entry_journal.active==peer_symbols and bot.entry_journal.slots.pending is None
        bot.feed.latest_owner_observation=(ranked(fresh),)
        with patch('installed_build_inputs.time_ns',lambda:clock[0]*1_000_000):
            gen,close,jobs=plan(bot)
            assert (gen,close)==(second_gen,end)
            assert tuple((req.tf,scope.symbol,scope.generation) for req,scope,_ in jobs)==(
                ('1m',symbol,second_gen),), (
                  code+'FRESH_NATIVE_PLAN_MISSING',len(jobs),plan.unplanned_checkpoint_count)
        print(code+'FRESH_GENERATION_NATIVE_MINUTE_PLAN_PASS',flush=True)
        original_callback(bot,sc,warm,jobs[0],clock,raw,code,old_scope=old_scope if mantra else None)
        assert bot.entry_journal.active==peer_symbols and bot.entry_journal.slots.pending is None
    finally:
        admission.close()
        store.db.close()
    print(code+'STALE_RPD_PEER_ROTATION_RETAINED_INSTALL_PASS')


def original_callback(bot,sc,warm,job,clock,minutes,code,*,old_scope=None):
    """Evidence from real packaged plan, adapter, binding and entry-trend method.

    HTTP body, response timings, and rank are bounded offline fixture inputs.
    No production transport, outer Worker loop, exchange fills or real verdict.
    """
    from capture import query_for
    from native_shadow_queue import Receipt
    from C11NativePaperCandidate import C11NativePaperCandidate
    from standalone_policy import StandalonePolicy
    from c11_primary_decision_seam_v1.exact_rpd5_join import join
    import pandas as pd
    task,scope,ticket=job
    adapter=sc.adapter
    assert adapter.reset(scope.generation,scope.end)
    assert adapter.register_original_dispatch(*job)
    query=query_for(task)
    by_open={bar.open_ms:bar for bar in minutes}
    def exchange_row(t):
        r=by_open[t]
        return (t,*map(str,(r.op,r.high,r.low,r.close,r.volume)),t+MINUTE-1,str(r.quote),1,'0','0','0')
    rows=tuple(map(exchange_row,range(int(query['startTime']),scope.end,MINUTE)))
    clock[0]+=200
    receipt=Receipt(task,ticket,task.request,clock[0],200,200,None,None,rows)
    simulated_wire=dict(method='GET',scheme='https',host='fapi.binance.com',path='/fapi/v1/klines',
        initial_request_uses_tls_verification=True,status=200,request_query=query,
        request_time_ms=task.request,response_time_ms=clock[0])
    adapter.capture.records[ticket]=adapter.capture.record(receipt,simulated_wire)
    assert adapter.accept_native(receipt), code+'ORIGINAL_1M_RESPONSE_NOT_ADMITTED'
    sc.marker=(scope.generation,scope.end)
    sc.covers={scope.pair:scope}
    sc.queue=N(accept_completed_original_scope=lambda *_:False)
    sc.tickets={}
    if old_scope is not None:
        assert old_scope.generation<scope.generation and old_scope.expires<=clock[0]
        assert sc.revisit_ready(old_scope,scope.pair,scope.end) is True, (
            code+'NATIVE_REBIND_DID_NOT_ARM')
        quarters=warm.frame(old_scope)
    else:
        assert warm.revisit(scope,scope.pair,scope.end) is True, code+'NATIVE_REVISIT_DID_NOT_ARM'
        quarters=warm.frame(scope)
    assert len(quarters)==260,code+'NATIVE_TERMINAL_BATCH_NOT_COMMITTED'
    frame=pd.DataFrame([(r.open_ms,r.op,r.high,r.low,r.close,r.volume) for r in quarters],
                      columns=['date','open','high','low','close','volume'])
    frame['date']=pd.to_datetime(frame['date'],unit='ms',utc=True)
    strategy=C11NativePaperCandidate(bot.config)
    bot.policy.slots=bot.entry_journal
    observed=[]
    original=bot.policy.bars.inputs
    def inputs(*a,**kw):
        primary,state=kw['primary'],kw['state']
        observed.append((primary[2].status,join(state.scope,clock[0],[state])[0]))
        return original(*a,**kw)
    active=sc.plan.accepted_candidate(scope)
    strategy.primary_inputs=lambda pair:StandalonePolicy.primary_inputs(bot.policy,bot,pair,active)
    called=[]
    def callback():
        called.append(True)
        return strategy.populate_entry_trend(frame,{'pair':scope.pair})
    with patch('standalone_policy.time.time_ns',lambda:clock[0]*1_000_000), \
            patch.object(bot.policy.bars,'inputs',side_effect=inputs):
        status,result=warm.publish(scope,lambda:frame,callback)
    assert status=='ORIGINAL_NATIVE_CALLBACK',(code+'NATIVE_STRATEGY_CALLBACK_MISSING',status)
    assert called==[True] and len(observed)==1 and observed[0][0]=='NO_SIGNAL' and observed[0][1] in ('PASS','VETO'),(
                code+'NATIVE_STRATEGY_INPUT_UNPROVEN',len(called),observed)
    assert not result['enter_long'].any(),code+'NEGATIVE_FIXTURE_ENTERED'
    assert warm.publish(scope,lambda:frame,callback)[0]=='HOLD_ALREADY_DRAINED' and called==[True]
    print(code+'INCIDENT_SHAPE_NATIVE_CALLBACK_ONCE_NO_SIGNAL',flush=True)


if __name__=='__main__':
    retained_data_crosses_original_publication_rotation('OPG_DEFAULT')
    retained_data_crosses_original_publication_rotation('OPG')
    retained_data_crosses_original_publication_rotation('MANTRA')
    main()
    main(peer_held=True)
    retained_data_crosses_original_publication_rotation('BLESS')
