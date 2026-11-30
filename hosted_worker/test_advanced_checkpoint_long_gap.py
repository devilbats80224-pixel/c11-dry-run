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


if __name__=='__main__':
    main()
    main(peer_held=True)


def bless_retained_data_crosses_original_publication_rotation():
    """BLESS-shaped old checkpoint and peer holding, with two signed-fact epochs.

    Values are synthetic; lifetimes, target/peer pairing, and warm-up geometry
    are derived from the observed ingress failure. No order decision is made.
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

    end=1796062500000
    cutoff=end-QUARTER
    start=cutoff-REQUIRED_QUARTERS*QUARTER
    listing=1758619800000
    old_observed=1795579286270
    symbol='BLESSUSDT'
    pair='BLESS/USDT:USDT'
    old=N(symbol=symbol,pair=pair,origin=listing,boundary=end,generation=9850,expires=end+25_263)
    fresh=N(symbol=symbol,pair=pair,origin=listing,boundary=end,generation=9851,expires=end+60_000)
    peer_symbol='COAIUSDT'
    peer=N(pair='COAI/USDT:USDT')
    clock=[end+21_427]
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
    assert checkpoint.next_open==1758769500000
    with store.db:
        store.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(symbol,checkpoint.pack()))
    raw=tuple(ClosedBar(t,end+11_593 if t>=cutoff else end+11_754,100,101,99,100,10,1000)
              for t in range(start,end,MINUTE))
    store.record(symbol,MINUTE,raw)
    def active(f):
        return f is current[0] and clock[0]<f.expires
    bot=N(_owned_revisit_no_positions=False,_owned_revisit_reconciled=True,
          _owned_revisit_protection_completed=True,config={'dry_run':True},
          entry_journal=N(ready=True,active={peer_symbol:(0,1)},slots=N(pending=None)))
    owner=N(store=store,check_store=lambda:None,tap=N(current=active),
            cold_delivery_window=lambda:True,cold_delivery_allows=active,worker=N(freqtrade=bot))
    owner.advanced_bootstrap_allowed=lambda f:BoundOwnerHistory.advanced_bootstrap_allowed(owner,f)
    admission=ColdSourceAdmission({},lambda:clock[0])
    def unexpected_network(*_):
        raise AssertionError('C11_BLESS_READY_CANDIDATE_UNEXPECTED_PUBLIC_REFETCH')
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
    warm=WarmReleaseBinding(N(worker=worker,wall=plan.wall,plan=plan,
          commit_and_decide=N(wants_multilane=lambda _:False),adapter=N(ready=N(store=store))))
    plan.warm_prepare=warm.eligible
    plan.warm_minute_span=warm.minute_span
    plan.warm_keep_legacy=lambda _:False
    try:
        with patch('installed_build_inputs.time_ns',lambda:clock[0]*1_000_000):
            bot.feed.latest_owner_observation=(ranked(old),)
            assert plan(bot)==(9850,end,()), 'C11_BLESS_OLD_RPD_INCORRECTLY_OFFERED_NATIVE_PLAN'
        decision=admission.offer_existing(owner,old)
        assert decision=='AUTO_RETAINED_MINUTES_QUEUED', 'C11_BLESS_RETAINED_DATA_NOT_QUEUED'
        admission.tick(owner,prepare_only=True)
        assert lane.active is not None
        _,prefix=lane.active[2].result(timeout=25)
        assert prefix.rpd.next_open==cutoff
        clock[0]=end+26_247
        with patch.object(Trade,'get_open_trades',return_value=[peer]):
            assert admission.tick(owner,ready_only=True) is False, 'C11_BLESS_EXPIRED_GENERATION_INSTALLED'
            assert store.segment(symbol)==advanced
            current[0]=fresh
            admission.refresh_delivery_facts(owner,(fresh,))
            assert lane.pending[symbol].fact is fresh
            assert admission.tick(owner,ready_only=True) is True, (
                'C11_BLESS_OLD_RPD_PEER_WINDOW_NO_INSTALL expected=fresh_generation_install')
        proof=store.contract_segment(symbol,listing,clock[0])
        assert proof is not None and proof.open_ms==start, (
            'C11_BLESS_OLD_RPD_PEER_WINDOW_NO_INSTALL actual=no_retained_contract')
        assert store.db.execute('SELECT count(*) FROM atr_er_checkpoint WHERE symbol=?',(symbol,)).fetchone()==(2,)
        assert store.db.execute(
            'SELECT first_missing_5m FROM retained_bootstrap_advanced_prior WHERE symbol=?',(symbol,)
        ).fetchone()==(checkpoint.next_open,)
        assert store.range(symbol,MINUTE,cutoff,end,clock[0])==raw[-15:]
        assert bot.entry_journal.active=={peer_symbol:(0,1)} and bot.entry_journal.slots.pending is None
        bot.feed.latest_owner_observation=(ranked(fresh),)
        with patch('installed_build_inputs.time_ns',lambda:clock[0]*1_000_000):
            gen,close,jobs=plan(bot)
            assert (gen,close)==(9851,end)
            assert tuple((req.tf,scope.symbol,scope.generation) for req,scope,_ in jobs)==(
                ('1m','BLESSUSDT',9851),), (
                  'C11_BLESS_FRESH_NATIVE_PLAN_MISSING',len(jobs),plan.unplanned_checkpoint_count)
        print('C11_BLESS_FRESH_GENERATION_NATIVE_MINUTE_PLAN_PASS',flush=True)
    finally:
        admission.close()
        store.db.close()
    print('C11_BLESS_STALE_RPD_PEER_ROTATION_RETAINED_INSTALL_PASS')


if __name__=='__main__':
    bless_retained_data_crosses_original_publication_rotation()
