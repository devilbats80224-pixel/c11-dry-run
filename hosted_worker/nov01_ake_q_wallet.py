"""Continue AKE's actual SQLite paper ledger at the naturally derived Q clock."""
from datetime import date, datetime, timezone
from math import isclose
from types import SimpleNamespace as N
from unittest.mock import patch

from causal_bars import ClosedBar, FIVE, HOUR, MINUTE, QUARTER
from entry_verdict_receipt import ADMISSION
from historical_public_inputs import kline_day
from native_candles import NativeCandles
from runtime_facts import EntryClock
from test_nov01_q_native_sweep import EXPECTED, LISTING, PAIR, SYM, derive, load

# Q public normalized metadata and bracket snapshot are independently pinned
# in the historical original; only these checked market fields are projected.
# Metadata 97ff6de7870a753aa05b014af6de1e3bd609400708b5a4115c31316ee1118630
# Tier snapshot 468f6ba9b98717f647c5c442b2325bb194cee8fde03a26bd0ff45598f8a368c5
TIERS = ((0,10000,20,.025,0),(10000,20000,10,.05,250),
         (20000,50000,5,.1,1250),(50000,100000,4,.125,2500),
         (100000,250000,3,.1667,6670),(250000,2500000,2,.25,27495),
         (2500000,5000000,1,.5,652495))


def bind_closed(store, label, width, start, stop):
    found = {}
    for day in (date(2026, 10, 31), date(2026, 11, 1)):
        for t, e, *x in kline_day(*load(label, day), SYM, label, day):
            if start <= t < stop:
                assert e <= EXPECTED
                found[t] = ClosedBar(t, e, *map(float, x))
    assert sorted(found) == list(range(start, stop, width)), ('C11_Q_NATIVE_SIZING_INPUT_GAP', label)
    rows = tuple(found[t] for t in sorted(found))
    store.record(SYM, width, rows)
    return rows


def after_ake_exit(bot, store, ake_trade_id):
    from freqtrade.exchange import Exchange
    from freqtrade.persistence import Order, Trade

    old = Trade.session.get(Trade, ake_trade_id)
    assert old is not None and not old.is_open and old.close_rate == .011242
    assert not Trade.get_open_trades() and Order.session.query(Order).count() == 2
    # A normal later PaperBot process reconciles the unmodified native ledger
    # into the campaign journal before new orders can claim released slots.
    assert bot.policy.reconcile_restart(bot), 'C11_AKE_Q_NATIVE_AKE_CLOSE_RECONCILE_REFUSED'
    assert bot.slots.active == {} and bot.slots.slots.tags.get(0) == (
        'AKEUSDT',1793474100000,1793484960000), 'C11_AKE_Q_NATIVE_AKE_SLOT_RELEASE_DIVERGENCE'
    bot.wallets.update()
    bankroll = bot.wallets.get_available_stake_amount()
    closed_profit = old.close_profit_abs
    print('C11_AKE_Q_SAME_NATIVE_WALLET_BEFORE_Q', bankroll, closed_profit, flush=True)
    assert isclose(bankroll, 974.23798665, rel_tol=0., abs_tol=.000001), (
        'C11_AKE_Q_NATIVE_BANKROLL_DIVERGENCE', 'expected 974.23798665 after AKE', bankroll, closed_profit)

    incoming = derive(store)
    assert incoming is not None and (incoming.symbol, incoming.end) == (SYM, EXPECTED)
    q = EXPECTED//QUARTER*QUARTER
    h = EXPECTED//HOUR*HOUR
    bind_closed(store, '5m', FIVE, q-9*FIVE, EXPECTED)
    bind_closed(store, '15m', QUARTER, q-3*QUARTER, q)
    hours = bind_closed(store, '1h', HOUR, h-2*HOUR, h)

    candidate = N(symbol=SYM, generation=18, expires_ns=99)
    bot.policy.bars = store
    bot.policy.candles = NativeCandles(store)
    bot.policy.facts = N(entry_clock=lambda *_: EntryClock(PAIR,EXPECTED,incoming.close,EXPECTED+MINUTE,True))
    bot.feed = N(candidate=lambda pair: candidate if pair == PAIR else None)
    bot.observed_ranked = lambda found: found is candidate
    bot._sweep_offer = bot.entry_journal.pending_sweep = incoming
    ex = bot.exchange
    ex._markets[PAIR] = dict(id=SYM, symbol=PAIR, active=True, linear=True, swap=True,
        settle='USDT', quote='USDT', base='Q', contractSize=1.,
        precision={'amount':1.,'price':.00001}, limits={'cost':{'max':None}},
        info={'onboardDate':LISTING,'filters':[
           dict(filterType='LOT_SIZE',stepSize='1',minQty='1',maxQty='30000000'),
           dict(filterType='MARKET_LOT_SIZE',stepSize='1',minQty='1',maxQty='5000000'),
           dict(filterType='PRICE_FILTER',tickSize='0.00001'),
           dict(filterType='MIN_NOTIONAL',notional='5')]})
    ex._leverage_tiers[PAIR] = [
        dict(minNotional=a,maxNotional=b,maxLeverage=c,maintenanceMarginRate=d,maintAmt=e)
        for a,b,c,d,e in TIERS]
    ex.price_to_precision = lambda _, v, **_k: round(v,5)
    ex.get_pair_base_currency = lambda _: 'Q'
    ex.get_max_leverage = lambda *_: 20.
    # Fixture callback for isolated 5x at the pinned first bracket; the
    # candidate planner still computes its independently buffered value.
    ex.get_liquidation_price = lambda *_a, **_k: incoming.close * .8 / .975
    ex.get_funding_fees = lambda **_: 0.
    now = EXPECTED+1000

    def hour_query(params):
        assert (params['symbol'],params['interval'],params['endTime']) == (SYM,'1h',h-1)
        return [[r.open_ms,str(r.op),str(r.high),str(r.low),str(r.close),
                 str(r.volume),r.received_ms-1,str(r.quote)] for r in hours]

    def book(_exchange, pair, limit):
        assert pair == PAIR and limit == 20
        # Explicit simulated book proxy at the independently discovered close.
        return {'symbol':pair,'timestamp':now,'asks':[[incoming.close,1000000.]],
                'bids':[[incoming.close-.00001,100.]]}

    ex._api.fapiPublicGetKlines = hour_query
    # The AKE sell fixture overrides the method on this instance. Remove it;
    # the Q buy must go through the native C11 wrapper to capture observed ask.
    # Supply the isolated market feed only at the upstream transport boundary.
    assert 'fetch_l2_order_book' in vars(ex)
    del ex.fetch_l2_order_book
    clock = datetime.fromtimestamp(now/1000,timezone.utc)
    trace = {'pair':PAIR,'end':EXPECTED,'reason':None,'attempted':False}
    token = ADMISSION.set(trace)
    try:
        with patch('time.time_ns',return_value=now*1_000_000), \
             patch('time.monotonic_ns',return_value=1), \
             patch('freqtrade.freqtradebot.datetime',wraps=datetime) as ft_clock, \
             patch('freqtrade.exchange.exchange.dt_now',return_value=clock), \
             patch('freqtrade.persistence.trade_model.dt_ts',return_value=now), \
             patch.object(Exchange,'fetch_l2_order_book',book):
            ft_clock.now.return_value = clock
            called = bot.execute_entry(PAIR,bot.wallets.get_trade_stake_amount(PAIR,3),enter_tag='c11_supplement')
    finally:
        ADMISSION.reset(token)
        # The native ArchivedRoutes.supplement caller always releases
        # these call-scoped markers, including after a valid own fill.
        bot.entry_journal.pending_sweep = None
        bot._sweep_offer = None
    assert called, ('C11_AKE_Q_SAME_NATIVE_WALLET_Q_ORDER_REFUSED', trace)
    (opened,) = Trade.get_open_trades()
    (order,) = opened.orders
    assert opened.pair == PAIR and order.status == 'closed'
    actual = (opened.amount, opened.stake_amount, opened.open_rate, opened.leverage)
    assert actual == (48968.,309.183952,.03157,5.), ('C11_AKE_Q_NATIVE_Q_SIZING_DIVERGENCE',actual)
    receipt = bot.entry_journal.paper_buy_receipt(PAIR,EXPECTED,order.order_id)
    assert receipt is not None, 'C11_AKE_Q_NATIVE_Q_PRECOMMIT_RECEIPT_MISSING'
    assert receipt[:3] == (.03157,.03157,.03157), ('C11_AKE_Q_NATIVE_Q_PRICE_RECEIPT_DIVERGENCE',receipt)
    assert Order.session.query(Order).count() == 3
    assert bot.slots.active.get(SYM) == (1,EXPECTED), 'C11_AKE_Q_NATIVE_SLOT_DIVERGENCE'
    print('C11_AKE_Q_SAME_NATIVE_WALLET_Q_FILLED_PERSISTED', EXPECTED, actual, flush=True)
    from nov01_q_hold_for_rsr import continue_q
    continue_q(bot, store, opened)
    from nov01_rsr_same_wallet import enter_rsr
    enter_rsr(bot,store)
