"""Native LA simulated exit after the same historical POWR/RED wallet.

Only the original archived 1m open and a controlled threshold bid go into
intrabar execution. The completed low is an offline assertion, never a
price, executable order book, captured fill, or input to live_choice.
"""
from datetime import date,datetime,timezone
from decimal import Decimal
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
from unittest.mock import patch

from causal_bars import ClosedBar,MINUTE
from causal_exit_basis import live_choice
from historical_public_inputs import kline_day
from live_signal_evidence import RuntimeRouteEvidence
from nov01_powr_same_wallet import FUNDING,RED,RED_ENTRY,RED_PAIR,advance_campaign,refresh_funding
from route_worker import ArchivedRoutes
from test_nov01_la_native_primary import END,PAIR,SYMBOL,load

DAY=date(2026,11,1)
TRAIL_PUBLISHED=1793538900000
EXIT_END=1793539620000
ACTIVE=EXIT_END-MINUTE
PRICE=.05845
REASON='ORIGINAL_ARMED_TRAIL_INTRABAR'
SOURCE_SHA='b14684802c271486896db03826a8abc03973984c4d88f459947a96c5b0c81c0a'
BRACKET_SHA='0fa337e0d0fa82a315deb1e8ff54c975d1b2319f54b1a848e5a5600434df1c5e'
QUANTITY=Decimal('4870.4')
ENTRY_PRICE=Decimal('.05793')
EXIT_PRICE=Decimal('.05845')
FEE=Decimal('.0005')
RED_FUNDING=Decimal('-.0371941063920')


def la_funding_bracket():
    raw=Path('/ake-input-tools/LAUSDT-funding-exit-bracket.json').read_bytes()
    assert sha256(raw).hexdigest()==BRACKET_SHA, 'C11_LA_EXIT_FUNDING_BRACKET_DIGEST'
    data=json.loads(raw,parse_float=Decimal)
    assert data['source_sha256']==SOURCE_SHA
    rows=tuple((k['fundingTime'],str(k['fundingRate']),str(k['markPrice'])) for k in data['bracket'])
    assert tuple(t for t,_,_ in rows)==(1793534400003,1793548800000)
    assert rows[0][0]<END<EXIT_END<rows[1][0], 'C11_LA_EXIT_FUNDING_CLOCK'
    return rows


def settle_la(bot,store,*,load_red,la):
    from freqtrade.persistence import Order,Trade

    from nov01_rsr_same_wallet import realized_reference
    state=bot._ci_prospective_wallet
    quantity=state['la'][0]
    has_red=state['red'] is not None
    red_pairs={RED_PAIR} if has_red else set()
    red_slots={RED:(0,RED_ENTRY)} if has_red else {}
    current={t.pair:t for t in Trade.get_open_trades()}
    assert set(current)==({PAIR}|red_pairs) and current[PAIR] is la
    assert bot.entry_journal.owns(la)
    assert (la.amount,la.open_rate,la.initial_stop_loss,la.leverage)==(float(quantity),float(ENTRY_PRICE),.05446,5.)
    red=current.get(RED_PAIR)
    red_funding=state['red_funding_at_la']
    if red is not None:
        red_qty=state['red'][0]
        assert RED_FUNDING*red_qty/Decimal(1808)==red_funding
        assert bot.entry_journal.owns(red) and (red.amount,red.open_rate)==(float(red_qty),.1382)
        red_id=red.id
        red_order_ids=tuple(o.order_id for o in red.orders)
    assert bot.slots.active==({SYMBOL:(1,END)}|red_slots)
    assert bot.slots.slots.tags==state['red_expected_tag']
    assert Order.session.query(Order).count()==9+has_red
    la_id=la.id

    first=advance_campaign(bot,store,la,load,SYMBOL,END,TRAIL_PUBLISHED)
    assert first.state.atr.guard.loss.author_armed and first.state.floor()==PRICE and not first.state.queue(), (
        'C11_LA_EXIT_ARMED_PUBLICATION_DIVERGENCE',first.state.floor(),first.state.queue())
    basis=advance_campaign(bot,store,la,load,SYMBOL,TRAIL_PUBLISHED,ACTIVE)
    assert basis.state.atr.guard.loss.author_armed and basis.state.floor()==PRICE and not basis.state.queue()
    if red is not None:
        red_basis=advance_campaign(bot,store,red,load_red,RED,END,ACTIVE)
        assert red_basis.state.old.held and not red_basis.state.queue()
        red_checkpoint=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(red_id,)).fetchone()
        assert red_checkpoint is not None

    closing={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(
        *load('1m',DAY),SYMBOL,'1m',DAY) if TRAIL_PUBLISHED<e<=EXIT_END}
    assert len(closing)==(EXIT_END-TRAIL_PUBLISHED)//MINUTE
    bar=closing[EXIT_END]
    assert (bar.op,bar.low)==(.05856,.05842) and closing[ACTIVE].low==.05855
    assert all(prior.low>PRICE for e,prior in closing.items() if e<EXIT_END)
    assert bar.low<=PRICE<bar.op
    assert live_choice(basis,bar.op,bar.op) is None, 'C11_LA_EXIT_OPEN_DID_NOT_STAY_HELD'
    assert live_choice(basis,bar.op,PRICE)==(REASON,PRICE), 'C11_LA_EXIT_ORIGINAL_DECISION_DIVERGENCE'
    now=ACTIVE+20_000
    assert not store.range(SYMBOL,MINUTE,ACTIVE,EXIT_END,now), 'C11_LA_EXIT_SAW_FUTURE_OHLC'

    funding_rows=la_funding_bracket()
    expected_funding=-sum((quantity*Decimal(rate)*Decimal(mark) for t,rate,mark in funding_rows
                           if END<t<=now),Decimal(0))
    assert expected_funding==0
    with patch.dict(FUNDING,{PAIR:funding_rows}):
        refresh_funding(bot,now)
    assert la.funding_fees==0
    if red is not None:
        assert isclose(red.funding_fees,float(red_funding),abs_tol=1e-11)
    clock=datetime.fromtimestamp(now/1000,timezone.utc)
    evidence=[]
    ex=bot.exchange

    def opening(data):
        assert data==dict(symbol=SYMBOL,interval='1m',startTime=ACTIVE,
                          endTime=EXIT_END-1,limit=1), 'C11_LA_EXIT_UNEXPECTED_EXTRA_KLINE'
        evidence.append('opening_only')
        # Count=1 represents the observed opening trade, never the completed
        # minute's trade count. Other future fields remain unavailable.
        return [[ACTIVE,str(bar.op),None,None,None,None,EXIT_END-1,None,1]]

    def rate(pair,**kw):
        assert pair==PAIR and kw==dict(side='exit',is_short=False,refresh=True)
        evidence.append('historical_threshold_bid_proxy')
        return PRICE

    def book(pair,limit):
        assert (pair,limit)==(PAIR,20)
        evidence.append('native_sell_depth_proxy')
        # Exactly one controlled executable bid; no unsourced opposite quote
        # and no simulated volume beyond the tested quantity.
        return {'symbol':pair,'timestamp':now,'bids':[[PRICE,float(quantity)]],'asks':[]}

    def archived_funding(**kw):
        assert (kw['pair'],kw['amount'],kw['is_short'])==(PAIR,float(quantity),False)
        opened=int(kw['open_date'].timestamp()*1000)
        assert END<=opened<now
        evidence.append('pinned_no_funding_window')
        return float(-sum((quantity*Decimal(rate)*Decimal(mark) for t,rate,mark in funding_rows
                          if opened<t<=now),Decimal(0)))

    routes=ArchivedRoutes(RuntimeRouteEvidence(None))
    with patch('time.time_ns',return_value=now*1_000_000), \
         patch('freqtrade.freqtradebot.datetime',wraps=datetime) as ft_clock, \
         patch('freqtrade.exchange.exchange.dt_now',return_value=clock), \
         patch('freqtrade.persistence.trade_model.dt_ts',return_value=now), \
         patch.object(ex._api,'fapiPublicGetKlines',side_effect=opening), \
         patch.object(ex,'get_rate',side_effect=rate), \
         patch.object(ex,'fetch_l2_order_book',side_effect=book), \
         patch.object(ex,'get_funding_fees',side_effect=archived_funding):
        ft_clock.now.return_value=clock
        assert routes.after_native_protection(bot,la), ('C11_LA_EXIT_NATIVE_DISPATCH_REFUSED',evidence)
        assert not routes.after_native_protection(bot,la), 'C11_LA_EXIT_DUPLICATE_DISPATCH'
    assert evidence==['opening_only','historical_threshold_bid_proxy','pinned_no_funding_window',
                      'native_sell_depth_proxy'], ('C11_LA_EXIT_INPUT_BOUNDARY_MISMATCH',evidence)
    assert not store.range(SYMBOL,MINUTE,ACTIVE,EXIT_END,now)

    Trade.session.remove()
    closed=Trade.session.get(Trade,la_id)
    (sell,)=tuple(o for o in closed.orders if o.ft_order_side=='sell')
    actual=(closed.is_open,closed.exit_reason,closed.close_rate,sell.order_type,sell.status,sell.safe_filled)
    assert actual==(False,REASON,PRICE,'market','closed',float(quantity)), ('C11_LA_EXIT_NATIVE_SQL_DIVERGENCE',actual)
    assert closed.funding_fees==0 and closed.fee_open==closed.fee_close==float(FEE)
    assert realized_reference(QUANTITY,ENTRY_PRICE,EXIT_PRICE)==Decimal('2.24919942')
    net=realized_reference(quantity,ENTRY_PRICE,EXIT_PRICE,expected_funding)
    assert isclose(closed.close_profit_abs,float(net),rel_tol=0,abs_tol=1e-8)
    assert bot.entry_journal.settled_route(closed,closed.orders)==(EXIT_END,REASON)
    assert bot.policy.reconcile_restart(bot), 'C11_LA_EXIT_NATIVE_RECONCILE_FAILED'
    remaining=Trade.get_open_trades()
    assert {item.pair for item in remaining}==red_pairs
    if has_red:
        (red_after,)=remaining
        assert (red_after.id,red_after.pair,red_after.amount,red_after.open_rate)==(red_id,RED_PAIR,float(red_qty),.1382)
        assert tuple(o.order_id for o in red_after.orders)==red_order_ids
        assert isclose(red_after.funding_fees,float(red_funding),abs_tol=1e-11)
        assert store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(red_id,)).fetchone()==red_checkpoint
    assert bot.slots.active==red_slots and bot.slots.slots.tags==state['red_expected_tag']
    assert Order.session.query(Order).count()==10+has_red
    bot.wallets.update()
    total,free=bot.wallets.get_total_stake_amount(),bot.wallets.get_available_stake_amount()
    expected_total=state['before_la'][0]+net
    expected_free=expected_total-(state['red'][1] if has_red else Decimal(0))
    assert isclose(total,float(expected_total),rel_tol=0,abs_tol=1e-8) and isclose(
        free,float(expected_free),rel_tol=0,abs_tol=1e-8), ('C11_LA_EXIT_SAME_WALLET_DIVERGENCE',total,free)
    print('C11_LA_SAME_NATIVE_WALLET_FINAL_TRAIL_SETTLED',EXIT_END,actual,
          closed.close_profit_abs,total,free,'historical_threshold_proxy',flush=True)
