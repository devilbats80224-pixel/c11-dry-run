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
