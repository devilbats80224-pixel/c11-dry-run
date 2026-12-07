"""The exact closed quarter must be repaired for a first-seen late candidate."""
from types import SimpleNamespace as N

from admission_minute_job import MinuteHistoryJob
from causal_bars import CausalBars, ClosedBar
from c11_primary_decision_seam_v1.rpd5_producer import SegmentStart
from native_cold_minute_page import M,Q
from native_minute_admission_loop import MinuteAdmissionLoop

def case(kind,advance_fives=0,rotate_during_read=False,early_rebind=False, prior_minute_only=False, terminal_fives_missing=False, checkpoint_ahead=False, parallel_late=False):
    E=Q*800
    clock=[E+(882_582 if parallel_late else 81_026)]
    symbol='LATEUSDT'
    proof=SegmentStart(symbol,E-300*Q,E-Q)
    fact=N(symbol=symbol,pair='LATE/USDT:USDT',origin=proof.open_ms,generation=14271,
           boundary=E,expires_ns=10**16)
    store=CausalBars(':memory:')
    store.set_segment(proof)
    active=[True]
    owner=N(run=N(wall=lambda:clock[0],closed=False,queue=N(inflight={})),store=store,
            tap=N(current=lambda f:f is fact and active[0]),check_store=lambda:None)
    lane=MinuteAdmissionLoop(owner,lambda _:None)
    lane.cycle_headroom=lambda: True
    out=[]
    lane.pending.offer=lambda j,f: (out.append((j,f)) is None)
    try:
        gaps={1,2,6,11,12,13}
        def minute(t):return ClosedBar(t,clock[0],100.,102.,99.,101.,10.,1030.)
        start=E-Q
        store.record(symbol,M,tuple(minute(start+i*M) for i in range(15) if i not in gaps))
        # An uninitialized checkpoint must not lose its active recovery lane
        # to an optional terminal page, even after the normal foreground minute.
        lane.offer_reviewed_repair=lambda f:'FIXTURE_PREREQUISITE_PENDING'
        lane.tick((fact,))
        assert not out,'C11_TERMINAL_COMPETES_WITH_COLD_RECOVERY'
        from rpd_checkpoint import RpdState
        F=5*M
        st=RpdState.start(proof)
        for t in range(proof.open_ms,E-Q,F):
            v=float(100+(t//F)%7)
            st.advance(ClosedBar(t,max(proof.proven_at_ms,t+F),v,v+2,v-1,v+1,50.,5100.),
                       max(proof.proven_at_ms,t+F))
        # A native 5m stream can already have advanced the original RPD
        # into this quarter while the distinct terminal 1m coverage is absent.
        for t in range(start,start+advance_fives*F,F):
            b=ClosedBar(t,max(proof.proven_at_ms,t+F),100.,102.,99.,101.,50.,5150.)
            store.record(symbol,F,(b,))
            st.advance(b,b.received_ms)
        predecessor=st.pack()
        with store.db:
            store.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(symbol,predecessor))
        from math import sin
        def quarter(t):
            v=100.+4.*sin((t//Q)/9.)
            return ClosedBar(t,t+Q,v,v+2.,v-1.,v+1.,150.,15450.)
        quarters=tuple(quarter(t) for t in range(E-260*Q,E-Q,Q))
        store.record(symbol,Q,quarters[:-1])
        # Recreate a late ranked, authenticated contract with an older
        # prefix page still outstanding. Its disjoint terminal minutes must
        # get a request in this same cycle, not after the prefix commits.
        # Prefetch must not provide decision authority or progress the ledger.
        if parallel_late:
            previous=quarters[-1].open_ms
            lane.tick((fact,),occupied_ranges=lambda _symbol: ((previous,previous+Q),))
            tails=[j for j,_ in out if j.late_terminal]
            assert [(j.start,j.stop) for j in tails]==[(start+M,start+3*M),
                (start+6*M,start+7*M),(start+11*M,start+14*M)], (
                'C11_LATE_TERMINAL_BLOCKED_BY_INFLIGHT_PREFIX')
            assert all(lane.authority(j,fact) for j in tails)
            assert not store.range(symbol,Q,start,E,clock[0])
            assert store.db.execute('SELECT payload FROM rpd_checkpoint').fetchall()==[(predecessor,)]
            # Compare the actual candidate close after its pending prefix and
            # terminal rows arrive, without rewinding this fixture clock.
            clock[0]=E+887_501
        out.clear()
        store.record(symbol,Q,quarters[-1:])
        lane.tick((fact,),occupied_ranges=lambda _symbol: ((start+6*M,start+7*M),))
        out[:]=[(j,f) for j,f in out if getattr(j,"late_terminal",False)]
        assert out,('C11_LATE_CANDIDATE_TERMINAL_NOT_SCHEDULED',advance_fives)
        assert [(j.start,j.stop) for j,_ in out]==[(start+M,start+3*M),(start+11*M,start+14*M)]
        if parallel_late:
            clock[0]=E+889_114
        for j,f in out:
            assert type(j) is MinuteHistoryJob and j.child().get('terminal_wire') is not True
            assert lane.authority(j,f)
            active[0]=False
            assert not lane.authority(j,f)
            active[0]=True
            jtimes=list(range(j.start,j.stop,M))
            rows=[[t,'100','102','99','101','10',t+M-1,'1030',1,'0','0','0'] for t in jtimes]
            lane.complete(j,f,(clock[0]-1,clock[0],rows))
        lane.flush_granted()
        assert len(list(store.db.execute('select open_ms from candle where width=?',(M,))))==14
        assert not store.range(symbol,Q,start,E,clock[0])
        out.clear()
        lane.tick((fact,))
        out[:]=[(j,f) for j,f in out if getattr(j,"late_terminal",False)]
        assert [(j.start,j.stop) for j,_ in out]==[(start+6*M,start+7*M)]
        j,f=out[0]
        if parallel_late:
            clock[0]=E+891_008
        t=start+6*M
        lane.complete(j,f,(clock[0]-1,clock[0],[[t,'100','102','99','101','10',t+M-1,'1030',1,'0','0','0']]))
        lane.flush_granted()
        assert len(store.range(symbol,M,start,E,clock[0]))==15
        assert len(store.range(symbol,Q,start,E,clock[0]))==1
        assert store.db.execute('SELECT payload FROM rpd_checkpoint').fetchall()==[(predecessor,)]
        out.clear()
        lane.tick((fact,))
        assert not any(j.late_terminal for j,_ in out)

        # The same real store must unlock the existing original publisher,
        # without an artificial early request or a second strategy callback.
        from decimal import Decimal
        from compiled_candidate_factory import OriginalPlan
        from rpd_checkpoint import RpdState
        from warm_release_binding import WarmReleaseBinding
        from pandas import DataFrame,to_datetime
        row=N(symbol=symbol,pair=fact.pair,generation=fact.generation,rank=1,
              ratio=Decimal('.20119646'),received_at=1,classification_seen_ns=1,
              expires_ns=(E+(897_400 if parallel_late else 687_054 if checkpoint_ahead else 146_046))*1_000_000)
        bot=N(feed=N(latest_owner_observation=(row,)),observed_ranked=lambda r:r is row,
              config={'dry_run':True},native_paper_exchange=lambda:True,
              _owned_revisit_protection_completed=True,_owned_revisit_reconciled=True)
        worker=N(freqtrade=bot)
        wall=lambda:clock[0]
        plan=OriginalPlan(worker,wall,lambda:wall()*1_000_000,lambda *_:None)
        from threading import get_ident
        from first_gate import FirstGate
        from unified_owner import UnifiedScheduler
        import json
        observed=[]
        scheduler=object.__new__(UnifiedScheduler)
        scheduler.thread=get_ident()
        scheduler.worker=worker
        scheduler.wall=wall
        scheduler.plan=plan
        scheduler.adapter=N(ready=N(store=store,latency_budget=100))
        scheduler.commit_and_decide=N(remaining=lambda:1000)
        scheduler.first_gate=FirstGate(observed.append)
        warm=WarmReleaseBinding(scheduler)
        if early_rebind:
            # Re-time only the synthetic history used in the earlier setup.
            # Recreate the observed ordering: old scope fenced, a fresh
            # confirmed batch durably lands all rows before the first minute.
            from coordinator import Scope
            original_scope=Scope(fact.pair,symbol,fact.generation-1,E,E+22_618)
            clock[0]=E+36_146
            with store.db:
                store.db.execute('UPDATE candle SET received_ms=? WHERE symbol=? AND open_ms>=? AND received_ms>?',
                                 (clock[0],symbol,start,clock[0]))
            owner.tap.facts=lambda:(fact,)
            owner.minute_admission=lane
            bot.strategy=N(_c11_native_entry_owner=N(holds={fact.pair:original_scope},spent=set()))
            bot._owned_revisit_no_positions=True
            scheduler.warm=warm
            scheduler.closed=False
            scheduler.marker=None
            scheduler.covers={}
            scheduler.isolated_history=owner

        plan.verified_readiness_at=warm.readiness_at
        assert plan.confirmed_readable_scope(fact.pair,E) is None
        active[0]=False
        assert not warm.prepare_late_close(owner,fact)
        assert plan.confirmed_readable_scope(fact.pair,E) is None
        assert not warm.prepare_late_close(owner,fact)
        assert [json.loads(p)['stage'] for p in observed]==([] if early_rebind else ['SOURCE_NOT_CURRENT']), 'C11_LATE_HANDOFF_UNEXPLAINED_SOURCE_REFUSAL'
        active[0]=True
        # Verified 23:45 CKB and USUAL: identical OHLCV, with one
        # binary representational ULP only in independently summed quote.
        # Let the original RPD and strategy decide without rewriting either feed.
        from math import inf,nextafter
        original_quote=store.range(symbol,F,start,start+F,wall())[0].quote
        verified_quote=nextafter(original_quote,inf)
        with store.db:
            store.db.execute('UPDATE candle SET quote=? WHERE symbol=? AND width=? AND open_ms=?',
                             (verified_quote,symbol,F,start))
        if kind=='independent-5m':
            # ACT shape: complete terminal one-minute basis, missing durable
            # wide bar and legitimate independent 5m with distinct close.
            with store.db:
                store.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms=?',(symbol,Q,start))
                store.db.execute('UPDATE candle SET close=100.5 WHERE symbol=? AND width=? AND open_ms=?',(symbol,F,start))
        if prior_minute_only:
            # Field shape: current quarter and RPD are complete. The immediately
            # preceding quarter has all 15 durable minutes, but no standalone
            # 15m row until the following boundary, so no new fetch is needed.
            prior=quarters[-1].open_ms
            with store.db:
                store.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms=?',
                                 (symbol,Q,prior))
            body=tuple(ClosedBar(t,prior+Q,100.,102.,99.,101.,10.,1030.)
                       for t in range(prior,prior+Q,M))
            store.record(symbol,M,body[:-1])
            assert not warm.prepare_late_close(owner,fact),'C11_INCOMPLETE_PREFIX_USED'
            assert not store.range(symbol,Q,prior,prior+Q,wall())
            store.record(symbol,M,body[-1:])
            assert warm.prepare_late_close(owner,fact),'C11_COMPLETE_PRIOR_MINUTES_NOT_USED'
            assert not store.range(symbol,Q,prior,prior+Q,wall()),'C11_RAW_WIDE_ROW_FABRICATED'
        if terminal_fives_missing:
            # 06:45 MAGIC: first 5m known and RPD has advanced through it;
            # last two 5m entries not yet in the native store, but every
            # authenticated constituent minute is already present in time.
            with store.db:
                store.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<?',
                                 (symbol,F,start+F,E))
            assert not store.range(symbol,F,start,E,wall())
            assert warm.prepare_late_close(owner,fact),'C11_COMPLETE_MINUTES_DID_NOT_RESUME_RPD'
            assert not store.range(symbol,F,start,E,wall()),'C11_RAW_FIVE_ROW_FABRICATED'
            assert store.db.execute('SELECT payload FROM rpd_checkpoint').fetchall()==[(predecessor,)], (
                'C11_DERIVED_FIVE_OVERWROTE_INDEPENDENT_CHECKPOINT')
            fives,raw=warm.late_five_basis(store,symbol,E,wall())
            assert not raw and [r.open_ms for r in fives]==list(range(start,E,F))
            assert fives[0].quote==verified_quote,'C11_VERIFIED_FIVE_REPLACED'
        if checkpoint_ahead:
            # EIGEN-shaped: the full current close has landed, then a later
            # authorized history pass advances the shared native cursor twice.
            # An immutable E anchor captured by that advancement still exists.
            clock[0]=E+642_276
            for at in (E,E+F):
                store.record(symbol,F,(ClosedBar(at,clock[0],149.,151.,148.,150.,50.,7550.),))
            advanced=store.rpd_progress(symbol,E+2*F,wall())
            assert advanced.next_open==E+2*F
            before=advanced.pack()
            anchor=store.db.execute('SELECT payload FROM rpd_quarter_anchor WHERE symbol=? AND origin=? AND clock=?',
                                    (symbol,proof.open_ms,E)).fetchone()[0]
            with store.db:
                store.db.execute('DELETE FROM rpd_quarter_anchor WHERE symbol=? AND origin=? AND clock=?',
                                 (symbol,proof.open_ms,E))
            assert not warm.prepare_late_close(owner,fact),'C11_LATE_ADVANCED_CURSOR_WITHOUT_EXACT_ANCHOR_USED'
            with store.db:
                store.db.execute('INSERT INTO rpd_quarter_anchor VALUES (?,?,?,?)',(symbol,proof.open_ms,E,anchor))
            assert warm.prepare_late_close(owner,fact),'C11_LATE_COMPLETE_CLOSE_LOST_TO_ADVANCED_RPD_CURSOR'
            assert store.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',(symbol,)).fetchone()==(before,)
        if early_rebind:
            # Old authority and absent current source both fail closed.
            bot.feed.latest_owner_observation=()
            scheduler._prepare_late_closes(bot)
            assert not warm.readable
            bot.feed.latest_owner_observation=(row,)
            bot.strategy._c11_native_entry_owner.holds.clear()
            scheduler._prepare_late_closes(bot)
            assert not warm.readable
            bot.strategy._c11_native_entry_owner.holds[fact.pair]=original_scope
            scheduler._prepare_late_closes(bot)
            assert plan.confirmed_readable_scope(fact.pair,E) is not None, 'C11_RECOVERED_EARLY_GENERATION_NOT_DELIVERED'
            offered=[]
            bot.strategy.analyze_pair=lambda pair:offered.append(pair)
            assert scheduler.advise_managed_after_protection(bot,late_only=True)==1
            assert offered==[fact.pair]
        elif not prior_minute_only and not terminal_fives_missing and not checkpoint_ahead:
            if parallel_late:
                clock[0]=E+892_180
            assert warm.prepare_late_close(owner,fact),(
            'C11_QUOTE_ROUNDING_SUPPRESSED_NATIVE_CALLBACK' if kind=='quote-ulp'
            else 'C11_INDEPENDENT_5M_AND_DERIVED_QUARTER_NOT_DELIVERED')
        assert not warm.prepare_late_close(owner,fact)
        packets=[json.loads(p) for p in observed]
        assert [x['stage'] for x in packets]==([] if early_rebind else ['SOURCE_NOT_CURRENT','QUARTER_PREFIX_MISSING','READABLE'] if prior_minute_only else ['SOURCE_NOT_CURRENT','RPD_NOT_AT_CLOSE','READABLE'] if checkpoint_ahead else ['SOURCE_NOT_CURRENT','READABLE'])
        assert all(set(x)=={'schema','symbol','generation','end_ms','observed_ms','stage'}
                   for x in packets), 'C11_LATE_DIAGNOSTIC_UNEXPECTED_FIELDS'
        assert store.range(symbol,F,start,start+F,wall())[0].quote==verified_quote
        if kind=='independent-5m':
            assert not store.range(symbol,Q,start,E,wall())
            assert store.range(symbol,F,start,start+F,wall())[0].close==100.5
        orig=original_scope if early_rebind else plan.provisional_scope(fact.pair,E)
        assert orig is not None
        assert warm.arm_late(orig,fact.pair,E)
        p=warm.late[2]
        frame=DataFrame(((b.open_ms,b.op,b.high,b.low,b.close,b.volume) for b in p.quarters),
                        columns=('date','open','high','low','close','volume'))
        frame['date']=to_datetime(frame['date'],unit='ms',utc=True)
        from unittest.mock import patch
        from standalone_policy import StandalonePolicy
        from entry_verdict_receipt import DIAGNOSTIC_SINK
        from native_entry_owner import NativeEntryOwner
        import json

        reads=[]
        candidate=[row]
        def original(dataframe,metadata):
            gate=bot._c11_native_primary_handoff
            assert gate.resolve(fact.pair,candidate[0],E) is not None
            # The current verified source can rotate after native commit but
            # before the real policy reads the candidate for that same quarter.
            if rotate_during_read and not reads:
                fresh=N(**{**vars(row),'generation':row.generation+1})
                bot.feed.latest_owner_observation=(fresh,)
                bot.observed_ranked=lambda r:r is fresh
                candidate[0]=fresh
            with patch('standalone_policy.time.time_ns',lambda:wall()*1_000_000):
                result=StandalonePolicy.primary_inputs(
                    N(bars=store,slots=N(ready=True)),bot,metadata['pair'],candidate[0])
            assert result is None, 'C11_FIXTURE_MUST_NOT_GENERATE_A_TRADE'
            reads.append(candidate[0].generation)
            return dataframe.assign(enter_long=0,enter_short=0)

        bot.timeframe='15m'
        bot.config['candle_type_def']='futures'
        bot.dp=N(ohlcv=lambda *args,**kwargs:frame)
        bot.primary_inputs=lambda _pair:None
        owner=NativeEntryOwner(
            trusted_owner_input=warm.publish_late,record=lambda *_:None,
            provisional=lambda p,e:orig if (p,e)==(fact.pair,E) else None,
            revisit_ready=warm.arm_late,
            renewal_ready=lambda p,s,e,g:warm.arm_late(p,s,e,minimum_generation=g))
        verdicts=[]
        tok=DIAGNOSTIC_SINK.set(lambda line:verdicts.append(json.loads(line)['reason']))
        def native():
            return owner.advise(bot,original,frame,{'pair':fact.pair})
        try:
            native()
            if rotate_during_read:
                assert verdicts==['NATIVE_HANDOFF_GENERATION_CHANGED'],(
                    'C11_LATE_READ_LOST_GENERATION_REASON',verdicts)
                fresh=candidate[0]
                assert owner.renewal_pending[(fact.pair,E)]==fresh.generation,(
                    'C11_LATE_READ_LOST_RENEWAL_EVIDENCE')
                # No ordinary bypass and no retry while the candidate is absent.
                assert not warm.arm_late(orig,fact.pair,E)
                bot.feed.latest_owner_observation=()
                assert not owner.one_public_revisit(bot,fact.pair)
                bot.feed.latest_owner_observation=(fresh,)
                assert owner.one_public_revisit(bot,fact.pair),(
                    'C11_LATE_PUBLISH_LOST_APPROVED_ONE_SHOT_RENEWAL')
                native()
                assert verdicts==['NATIVE_HANDOFF_GENERATION_CHANGED','NO_PRIMARY_SIGNAL']
                assert reads==[fresh.generation,fresh.generation]
                assert not owner.one_public_revisit(bot,fact.pair)
            else:
                assert verdicts==['NO_PRIMARY_SIGNAL']
                assert reads==[row.generation]
                assert not warm.arm_late(orig,fact.pair,E)
        finally:
            DIAGNOSTIC_SINK.reset(tok)
        clock[0]=E+Q
        assert not j.valid(clock[0])
    finally:
        lane.close()

for kind in ("quote-ulp","independent-5m"):
    case(kind)
for n in (1,2):
    case("quote-ulp",n)
case('quote-ulp',rotate_during_read=True)
case('quote-ulp',early_rebind=True)
case('quote-ulp',prior_minute_only=True)
case('quote-ulp',advance_fives=1,terminal_fives_missing=True)
case('quote-ulp',checkpoint_ahead=True)
case('quote-ulp',parallel_late=True)
print('C11_LATE_CANDIDATE_DYNAMIC_GAPS_AND_ORIGINAL_CALLBACK_PASS')
