"""Exercise the real RSR trail and native paper sell using an explicit archive proxy."""
from datetime import date,datetime,timezone
from types import SimpleNamespace as N
from unittest.mock import patch
from math import isclose

from causal_bars import ClosedBar,FIVE,HOUR,MINUTE,QUARTER
from closed_minute_basis import project_closed_minutes
from historical_public_inputs import kline_day,oi_day
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore
from route_worker import ArchivedRoutes
from test_nov01_rsr_native_primary import END as ENTERED,PAIR,SYMBOL,load
from test_nov01_red_native_primary import END as START

DAY=date(2026,11,1)
EXIT_CLOSE=1793508120000  # Taipei 12:42 closes 12:41 candle
ACTIVE=EXIT_CLOSE-MINUTE
PRICE=.001556
WHY='ORIGINAL_ARMED_TRAIL_INTRABAR'


def continue_rsr_exit(bot,store):
    from freqtrade.persistence import Order,Trade

    before={t.pair:t for t in Trade.get_open_trades()}
    from nov01_rsr_same_wallet import realized_reference
    state=bot._ci_prospective_wallet
    has_red=state['red'] is not None
    red_set={'RED/USDT:USDT'} if has_red else set()
    red_slots={'REDUSDT':(0,START)} if has_red else {}
    assert set(before)=={PAIR,'Q/USDT:USDT'}|red_set
    held=before[PAIR]
    trade_id=held.id
    expected_qty=state['rsr'][0]
    assert held.amount==float(expected_qty) and bot.entry_journal.owns(held)
    assert bot.policy.facts.campaign_entry(held)==(ENTERED,held.amount)
    minute={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load('1m',DAY),SYMBOL,'1m',DAY)
            if START<e<=EXIT_CLOSE}
    assert tuple(minute)==tuple(range(START+MINUTE,EXIT_CLOSE+MINUTE,MINUTE))
    hours={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load('1h',DAY),SYMBOL,'1h',DAY)
           if START<e<=ACTIVE}
    observer=ObserverStore(':memory:')
    for t,q in oi_day(*load('metrics',DAY),SYMBOL,DAY,quantity=True):
        if START-7*FIVE<=t<=ACTIVE-FIVE:
            observer.quantity(SYMBOL,t,t,t,dict(symbol=SYMBOL,timestamp=t,sumOpenInterest=str(q)))
    routes=ArchivedRoutes(RuntimeRouteEvidence(N(weak=observer.weak_quantity_pair)))
    bot.archived_routes=routes
    try:
        for E in range(START+MINUTE,ACTIVE+MINUTE,MINUTE):
            now=E+1000
            store.record(SYMBOL,MINUTE,(minute[E],))
            for width in FIVE,QUARTER:
                if E%width==0:
                    projected=project_closed_minutes(store,SYMBOL,width,E-width,E,now)
                    assert projected,('C11_RSR_EXIT_BAR_PROJECTION_MISSING',E,width)
                    if not store.range(SYMBOL,width,E-width,E,now):
                        store.record(SYMBOL,width,projected)
            if E%HOUR==0:
                assert E in hours,('C11_RSR_EXIT_HOUR_MISSING',E)
                store.record(SYMBOL,HOUR,(hours[E],))
            with patch('time.time_ns',return_value=now*1_000_000):
                basis=routes.evidence.exit(bot,held,E)
            if basis is None:
                saved=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade_id,)).fetchone()
                raise AssertionError(('C11_RSR_EXIT_HOLDING_FIRST_GUARD',E,saved))
            assert basis.state.old.last_E==basis.state.atr.last_E==E
        assert basis.active==ACTIVE
        target=minute[EXIT_CLOSE]
        assert not store.range(SYMBOL,MINUTE,ACTIVE,EXIT_CLOSE,ACTIVE+1000)
        assert target.low<=PRICE<target.op and basis.state.atr.guard.loss.author_armed
        assert basis.state.floor()==PRICE, (
            'C11_RSR_OFFICIAL_INTRABAR_FLOOR_DIVERGENCE',basis.state.floor(),
            target.op,target.low,basis.state.atr.guard.loss.author_armed)
        # Input to the simulator is NOT live bid data and is not a forecast.
        # Archived minute low proves crossing; use original threshold as an
        # explicit executable bid proxy. Only forward the active opening to
        # the runner, never that minute's future OHLC/quote.
        now=ACTIVE+20_000
        clock=datetime.fromtimestamp(now/1000,timezone.utc)
        reads=[]

        def opening(params):
            assert params['symbol']==SYMBOL and params['startTime']==ACTIVE
            reads.append('opening')
            return [[ACTIVE,str(target.op),0,0,0,0,EXIT_CLOSE-1,0,1]]

        def rate(pair,**_):
            assert pair==PAIR
            reads.append('proxy_bid')
            return PRICE

        def book(pair,limit):
            assert (pair,limit)==(PAIR,20)
            reads.append('native_paper_fill_book_proxy')
            return {'symbol':pair,'timestamp':now,'bids':[[PRICE,2*held.amount]],
                    'asks':[[PRICE+.000001,held.amount]]}

        ex=bot.exchange
        ex._api.fapiPublicGetKlines=opening
        ex.get_rate=rate
        ex.fetch_l2_order_book=book
        with patch('time.time_ns',return_value=now*1_000_000), \
             patch('freqtrade.freqtradebot.datetime',wraps=datetime) as ft_clock, \
             patch('freqtrade.exchange.exchange.dt_now',return_value=clock), \
             patch('freqtrade.persistence.trade_model.dt_ts',return_value=now):
            ft_clock.now.return_value=clock
            done=routes.after_native_protection(bot,held)
            duplicate=routes.after_native_protection(bot,held)
        assert done and not duplicate, ('C11_RSR_EXIT_NATIVE_DISPATCH_REFUSED',done,duplicate,reads)
        Trade.session.remove()
        closed=Trade.session.get(Trade,trade_id)
        sells=[o for o in closed.orders if o.ft_order_side=='sell']
        assert len(sells)==1 and reads==['opening','proxy_bid','native_paper_fill_book_proxy'],reads
        sell=sells[0]
        actual=(closed.is_open,closed.exit_reason,closed.close_rate,sell.order_type,sell.status,sell.safe_filled)
        assert actual==(False,WHY,PRICE,'market','closed',float(expected_qty)), ('C11_RSR_EXIT_SQLITE_DIVERGENCE',actual)
        assert realized_reference(715999,.00153,PRICE)==type(expected_qty)('17.51118754')
        state['rsr_net']=realized_reference(expected_qty,.00153,PRICE)
        assert isclose(closed.close_profit_abs,float(state['rsr_net']),abs_tol=.00000001)
        assert bot.entry_journal.settled_route(closed,closed.orders)==(EXIT_CLOSE,WHY)
        assert bot.policy.reconcile_restart(bot), 'C11_RSR_EXIT_SLOT_RECONCILE_FAILED'
        assert bot.slots.active==({'QUSDT':(1,1793496900000)}|red_slots)
        assert bot.slots.slots.tags==state['red_expected_tag'] and Order.session.query(Order).count()==5+has_red
        assert {t.pair for t in Trade.get_open_trades()}=={'Q/USDT:USDT'}|red_set
        print('C11_RSR_SAME_NATIVE_WALLET_ARMED_TRAIL_EXIT_PERSISTED',
              EXIT_CLOSE,actual,closed.close_profit_abs,'historical_threshold_proxy',flush=True)
    finally:
        observer.db.close()
