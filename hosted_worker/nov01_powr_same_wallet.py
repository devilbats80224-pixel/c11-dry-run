"""Carry the proven native Q/RSR/RED ledger through POWR entry and exit."""
from datetime import date,datetime,timezone
from decimal import Decimal
from math import isclose
from types import SimpleNamespace as N
from unittest.mock import patch

from causal_bars import ClosedBar,FIVE,HOUR,MINUTE,QUARTER
from closed_minute_basis import project_closed_minutes
from historical_public_inputs import kline_day,oi_day
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore
from route_worker import ArchivedRoutes
from nov01_powr_native_order import enter_powr
from test_nov01_powr_native_primary import END,PAIR,SYMBOL,derive,load
from test_nov01_red_native_primary import END as RED_ENTRY,load as red_archive

RED_PAIR='RED/USDT:USDT'
RED='REDUSDT'
POWR_EXIT_CLOSE=1793525520000
POWR_EXIT_ACTIVE=POWR_EXIT_CLOSE-MINUTE
DAY=date(2026,11,1)
PRICE=.06490
WHY='ORIGINAL_ARMED_TRAIL_INTRABAR'

# Official public funding receipts, never native live balance. RED source
# 485459f39986234e8b58a3c139f931d73b8bf0bcc4508c2d2b39a6d87532f164;
# POWR source 454c1370047fd40fdfdaec3e79ad49b37ce86b9aefe33e260b0633bf7a7477b3.
FUNDING={
    RED_PAIR:((1793505600001,'.00005','.13792698'),(1793520000003,'.00005','.13815285'),
              (1793534400003,'.00005','.1353594')),
    PAIR:((1793520000003,'-.00975809','.06237'),),
}


def refresh_funding(bot,at):
    """Run Freqtrade’s funding update from official as-of observations."""
    from freqtrade.persistence import Trade

    def archived(**k):
        pair=k['pair']
        assert not k['is_short'] and pair in FUNDING
        entry=int(k['open_date'].timestamp()*1000)
        amount=Decimal(str(k['amount']))
        return float(-amount*sum(Decimal(rate)*Decimal(mark) for t,rate,mark in FUNDING[pair]
                                 if entry<t<=at))
    with patch.object(bot.exchange,'get_funding_fees',side_effect=archived):
        bot.update_funding_fees()
    for trade in Trade.get_open_trades():
        expected=archived(pair=trade.pair,amount=trade.amount,is_short=trade.is_short,
                          open_date=trade.date_last_filled_utc)
        assert trade.funding_fees==expected,('C11_POWR_WALLET_FUNDING_AS_OF_DIVERGENCE',trade.pair,at)
    Trade.commit()


def advance_campaign(bot,store,trade,archive,symbol,start,end):
    """Recompute original native state on official closed inputs one minute at a time."""
    candles={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*archive('1m',DAY),symbol,'1m',DAY)
             if start<e<=end}
    hours={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*archive('1h',DAY),symbol,'1h',DAY)
           if start<e<=end}
    assert tuple(candles)==tuple(range(start+MINUTE,end+MINUTE,MINUTE)), (
        'C11_POWR_WALLET_HOLDING_SOURCE_GAP',symbol,start,end)
    observer=ObserverStore(':memory:')
    for t,q in oi_day(*archive('metrics',DAY),symbol,DAY,quantity=True):
        if t>=start-7*FIVE and t+FIVE-1<=end:
            observer.quantity(symbol,t,t,t+FIVE-1,dict(symbol=symbol,timestamp=t,sumOpenInterest=str(q)))
    routes=ArchivedRoutes(RuntimeRouteEvidence(N(weak=observer.weak_quantity_pair)))
    campaign=bot.policy.facts.campaign_entry(trade)
    assert campaign is not None and campaign[0]<=start
    first=bot.policy.facts.risk_replay_start(trade,campaign[0])
    assert type(first) is int
    try:
        for E,bar in candles.items():
            now=E+1000
            store.record(symbol,MINUTE,(bar,))
            for width in (FIVE,QUARTER):
                if E%width==0:
                    projected=project_closed_minutes(store,symbol,width,E-width,E,now)
                    assert len(projected)==1, ('C11_POWR_WALLET_HOLDING_PROJECTION_GAP',symbol,E,width)
                    if not store.range(symbol,width,E-width,E,now):
                        store.record(symbol,width,projected)
            if E in hours:
                store.record(symbol,HOUR,(hours[E],))
            if E<=first:
                continue
            with patch('time.time_ns',return_value=now*1_000_000):
                result=routes.evidence.exit(bot,trade,E)
            if result is None:
                raw=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()
                from causal_exit_basis import Holding
                checkpoint=Holding.restore(raw[0]) if raw else None
                raise AssertionError(('C11_POWR_WALLET_FIRST_HOLDING_DIVERGENCE',symbol,E,
                      checkpoint.old.last_E if checkpoint else None,
                      checkpoint.blocked if checkpoint else None))
            assert (result.state.old.last_E,result.state.atr.last_E)==(E,E)
        assert result.active==end
        return result
    finally:
        observer.db.close()


def continue_powr(bot,store):
    from freqtrade.persistence import Order,Trade

    state=bot._ci_prospective_wallet
    has_red=state['red'] is not None
    open_trades=Trade.get_open_trades()
    assert {trade.pair for trade in open_trades}==({RED_PAIR} if has_red else set())
    red=open_trades[0] if has_red else None
    if red is not None:
        assert bot.entry_journal.owns(red)
        # Native risk requirements for the existing RED stay in force.
        red_basis=advance_campaign(bot,store,red,red_archive,RED,RED_ENTRY,END)
        assert red_basis.state.old.held
        refresh_funding(bot,END+1000)
        with patch('time.time_ns',return_value=(END+1000)*1_000_000):
            assert bot.policy.facts.position_state(bot,red,END) is not None, (
                'C11_POWR_WALLET_RED_INCUMBENT_RISK_UNAVAILABLE')
    # RSR exit used an isolated override on this instance. Restore the native
    # method before POWR hands the archived controlled ask to the base transport.
    assert 'fetch_l2_order_book' in vars(bot.exchange)
    del bot.exchange.fetch_l2_order_book
    opened=enter_powr(bot,store,derive(store),isolated=False)
    assert bot.entry_journal.owns(opened)
    trade_id=opened.id
    if red is not None:
        advance_campaign(bot,store,red,red_archive,RED,END,POWR_EXIT_ACTIVE)
    basis=advance_campaign(bot,store,opened,load,SYMBOL,END,POWR_EXIT_ACTIVE)
    assert basis.state.atr.guard.loss.author_armed and basis.state.floor()==PRICE,(
        'C11_POWR_WALLET_ORIGINAL_ARMED_TRAIL_MISMATCH',basis.state.floor())
    (target,)=tuple(ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(
        *load('1m',DAY),SYMBOL,'1m',DAY) if e==POWR_EXIT_CLOSE)
    assert (target.op,target.low)==(.06511,.06478) and target.low<=PRICE<target.op
    now=POWR_EXIT_ACTIVE+20_000
    assert not store.range(SYMBOL,MINUTE,POWR_EXIT_ACTIVE,POWR_EXIT_CLOSE,now)
    refresh_funding(bot,now)
    clock=datetime.fromtimestamp(now/1000,timezone.utc)
    evidence=[]
    ex=bot.exchange
    from nov01_rsr_same_wallet import realized_reference
    qty=state['powr'][0]
    assert opened.amount==float(qty)
    funding=qty*Decimal('.00975809')*Decimal('.06237')
    assert END<1793520000003<POWR_EXIT_CLOSE

    def opening(params):
        assert params['symbol']==SYMBOL and params['startTime']==POWR_EXIT_ACTIVE
        evidence.append('opening_only')
        return [[POWR_EXIT_ACTIVE,str(target.op),0,0,0,0,POWR_EXIT_CLOSE-1,0,1]]

    def rate(pair,**_):
        assert pair==PAIR
        evidence.append('threshold_quote_proxy')
        return PRICE

    def book(pair,limit):
        assert (pair,limit)==(PAIR,20)
        evidence.append('native_sell_book_proxy')
        return {'symbol':pair,'timestamp':now,'bids':[[PRICE,2*opened.amount]],
                'asks':[[PRICE+.00001,opened.amount]]}

    def funding_fees(**kw):
        assert (kw['pair'],kw['amount'],kw['is_short'])==(PAIR,opened.amount,False)
        assert END<=int(kw['open_date'].timestamp()*1000)<1793520000003
        evidence.append('archived_funding')
        return float(funding)

    def kline_dispatch(params):
        if params['symbol']==SYMBOL and params.get('startTime')==POWR_EXIT_ACTIVE:
            return opening(params)
        raise AssertionError(('C11_POWR_WALLET_UNEXPECTED_EXTRA_INPUT',params['symbol'],params['interval']))

    # Re-read the already-persisted exact holding via the real native route.
    # No scheduled weak calculation can recur on the same closed clock.
    routes=ArchivedRoutes(RuntimeRouteEvidence(None))
    with patch('time.time_ns',return_value=now*1_000_000), \
         patch('freqtrade.freqtradebot.datetime',wraps=datetime) as ft_clock, \
         patch('freqtrade.exchange.exchange.dt_now',return_value=clock), \
         patch('freqtrade.persistence.trade_model.dt_ts',return_value=now), \
         patch.object(ex._api,'fapiPublicGetKlines',side_effect=kline_dispatch), \
         patch.object(ex,'get_rate',side_effect=rate), \
         patch.object(ex,'fetch_l2_order_book',side_effect=book), \
         patch.object(ex,'get_funding_fees',side_effect=funding_fees):
        ft_clock.now.return_value=clock
        done=routes.after_native_protection(bot,opened)
        duplicate=routes.after_native_protection(bot,opened)
    assert done and not duplicate, ('C11_POWR_WALLET_ORIGINAL_TRAIL_DISPATCH_REFUSED',evidence)
    Trade.session.remove()
    closed=Trade.session.get(Trade,trade_id)
    (sell,)=tuple(o for o in closed.orders if o.ft_order_side=='sell')
    actual=(closed.is_open,closed.exit_reason,closed.close_rate,sell.order_type,sell.status,sell.safe_filled)
    assert actual==(False,WHY,PRICE,'market','closed',float(qty)), ('C11_POWR_WALLET_SQL_DIVERGENCE',actual)
    assert evidence==['opening_only','threshold_quote_proxy','archived_funding','native_sell_book_proxy'],evidence
    archived_funding=Decimal(22872)*Decimal('.00975809')*Decimal('.06237')
    assert realized_reference(22872,.06264,PRICE,archived_funding)==Decimal('64.15234790')
    state['powr_net']=realized_reference(qty,.06264,PRICE,funding)
    assert isclose(closed.close_profit_abs,float(state['powr_net']),rel_tol=0,abs_tol=1e-8)
    assert isclose(closed.funding_fees,float(funding),rel_tol=0,abs_tol=1e-10)
    assert bot.entry_journal.settled_route(closed,closed.orders)==(POWR_EXIT_CLOSE,WHY)
    assert bot.policy.reconcile_restart(bot), 'C11_POWR_WALLET_SLOT_RECONCILE_FAILED'
    assert bot.slots.active==({RED:(0,RED_ENTRY)} if has_red else {})
    assert bot.slots.slots.tags==state['red_expected_tag']
    assert Order.session.query(Order).count()==8+has_red
    assert {t.pair for t in Trade.get_open_trades()}==({RED_PAIR} if has_red else set())
    bot.wallets.update()
    total,free=bot.wallets.get_total_stake_amount(),bot.wallets.get_available_stake_amount()
    expected_total=state['before_powr'][0]+state['powr_net']
    expected_free=expected_total-(state['red'][1] if has_red else Decimal(0))
    state['before_la']=(expected_total,expected_free)
    assert isclose(total,float(expected_total),rel_tol=0,abs_tol=1e-8) and isclose(
        free,float(expected_free),rel_tol=0,abs_tol=1e-8),('C11_POWR_WALLET_PRELA_BALANCE_DIVERGENCE',total,free)
    print('C11_POWR_SAME_NATIVE_WALLET_TRAIL_SETTLED_PRELA',POWR_EXIT_CLOSE,actual,
          closed.close_profit_abs,total,free,'historical_threshold_proxy',flush=True)
    from pathlib import Path
    from nov01_la_same_wallet_handoff import continue_into_la
    evidence=Path('/ake-input-tools/REDUSDT-funding-before-la.json').read_bytes()
    continue_into_la(bot,store,load_red=red_archive,funding_receipt=evidence)
