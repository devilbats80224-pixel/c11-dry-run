"""Accept only real post-POWR native settlement before the LA historical buy.

The integrated runner supplies the archive loader and the native Freqtrade
funding refresh for RED. This helper does not create precursor positions,
change trade funding, or alter the active deployment.
"""
from decimal import Decimal
from hashlib import sha256
from math import isclose
import json
from unittest.mock import patch

from causal_bars import MINUTE
from nov01_la_native_order import enter_la
from causal_exit_basis import Holding
from nov01_powr_same_wallet import POWR_EXIT_ACTIVE, advance_campaign, refresh_funding
from test_nov01_la_native_primary import END,derive

RED='REDUSDT'
PAIR='RED/USDT:USDT'
ENTERED=1793502900000
POWR_EXIT_CLOSE=1793525520000
# Three public rows extracted from source receipt 485459f39986234e8b58a3c139f931d73b8bf0bcc4508c2d2b39a6d87532f164.
FUNDING_SHA='ee6b035eeeecbfebd6b24cd6ec299ad8806c06071d6209e1ae5f83b60c5cc42d'
FUNDING_TIMES=(1793505600001,1793520000003,1793534400003)


def reference_red_funding(blob,now,qty=Decimal(1808)):
    assert sha256(blob).hexdigest()==FUNDING_SHA, 'C11_LA_RED_FUNDING_PROVENANCE_MISMATCH'
    roots=json.loads(blob,parse_float=Decimal)
    rows=tuple((x['fundingTime'],x['fundingRate'],x['markPrice']) for x in roots
               if ENTERED<x['fundingTime']<=min(now,END))
    assert tuple(x[0] for x in rows)==tuple(t for t in FUNDING_TIMES if t<=now), (
        'C11_LA_RED_FUNDING_CLOCK_GAP',tuple(x[0] for x in rows))
    return -sum((qty*mark*rate for _,rate,mark in rows),Decimal(0))


def continue_into_la(bot,store,*,load_red,funding_receipt):
    from freqtrade.persistence import Order,Trade

    bot.wallets.update()
    money=(bot.wallets.get_total_stake_amount(),bot.wallets.get_available_stake_amount())
    state=bot._ci_prospective_wallet
    has_red=state['red'] is not None
    assert all(isclose(n,float(w),abs_tol=.000001) for n,w in zip(money,state['before_la'])), (
        'C11_LA_REAL_POST_POWR_WALLET_MISMATCH',money)
    powr=[t for t in Trade.get_trades().all() if t.pair=='POWR/USDT:USDT']
    assert len(powr)==1 and not powr[0].is_open and isclose(powr[0].close_profit_abs,float(state['powr_net']),abs_tol=1e-8)
    assert bot.entry_journal.settled_route(powr[0],powr[0].orders)==(POWR_EXIT_CLOSE,'ORIGINAL_ARMED_TRAIL_INTRABAR')
    assert bot.slots.active==({RED:(0,ENTERED)} if has_red else {})
    assert bot.slots.slots.tags==state['red_expected_tag']
    assert Order.session.query(Order).count()==8+has_red
    if has_red:
        red_qty=state['red'][0]
        (red,)=Trade.get_open_trades()
        assert (red.pair,red.amount,red.open_rate,red.initial_stop_loss)==(PAIR,float(red_qty),.1382,.13)
        assert bot.entry_journal.owns(red) and bot.policy.facts.campaign_entry(red)==(ENTERED,float(red_qty))
        head=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(red.id,)).fetchone()
        assert head is not None, 'C11_LA_MISSING_INHERITED_RED_NATIVE_CHECKPOINT'
        restored=Holding.restore(head[0])
        assert not restored.blocked and restored.old.last_E==restored.atr.last_E==POWR_EXIT_ACTIVE, (
            'C11_LA_RED_CHECKPOINT_AS_OF_MISMATCH',restored.old.last_E,restored.atr.last_E,restored.blocked)
        result=advance_campaign(bot,store,red,load_red,RED,POWR_EXIT_ACTIVE,END)
        assert result.active==END and not result.state.queue()
        now=END+1000
        with patch('time.time_ns',return_value=now*1_000_000):
            refresh_funding(bot,now)
            fact=bot.policy.facts.position_state(bot,red,END)
        want=reference_red_funding(funding_receipt,END,red_qty)
        state['red_funding_at_la']=want
        assert len(FUNDING_TIMES)==3 and reference_red_funding(funding_receipt,1793534400002,red_qty)!=want
        assert fact is not None and isclose(fact.funding,float(want),abs_tol=1e-8), (
            'C11_LA_RED_ACTUAL_FUNDING_UNAVAILABLE',getattr(fact,'funding',None),str(want))
        print('C11_LA_ACTUAL_POST_POWR_WALLET_AND_RED_PROTECTION_READY',END,money,fact.mark,fact.stop(),fact.funding,
              flush=True)
    else:
        assert not Trade.get_open_trades()
        state['red_funding_at_la']=Decimal(0)
        print('C11_LA_ACTUAL_POST_POWR_WALLET_NO_RED',END,money,flush=True)
    entered=enter_la(bot,store,derive(store),isolated=False)
    trade_id=entered.id
    native_order_ref=entered.orders[0].order_id
    Trade.session.remove()
    readback=Trade.session.get(Trade,trade_id)
    assert readback.is_open and readback.amount==float(state['la'][0]) and readback.orders[0].order_id==native_order_ref
    assert bot.entry_journal.owns(readback), 'C11_LA_SQL_NATIVE_CUSTODY_LOST'
    assert bot.slots.active==({'LAUSDT':(1,END)}|({RED:(0,ENTERED)} if has_red else {}))
    assert bot.slots.slots.tags==state['red_expected_tag']
    assert Order.session.query(Order).count()==9+has_red
    print('C11_LA_SAME_NATIVE_WALLET_POWR_REPLACEMENT_BASIS_PERSISTED',END,readback.amount,
          readback.stake_amount,readback.open_rate,9+has_red,flush=True)
    from nov01_la_same_wallet_settlement import settle_la
    settle_la(bot,store,load_red=load_red,la=readback)
