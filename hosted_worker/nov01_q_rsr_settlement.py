"""Continue native filled Q through the historical old-stop touch, not an injected fill."""
from datetime import date,datetime,timezone
from decimal import Decimal
from math import isclose
from unittest.mock import patch
from types import SimpleNamespace as N

from causal_bars import ClosedBar, MINUTE, FIVE, HOUR, QUARTER
from causal_exit_basis import Holding
from closed_minute_basis import project_closed_minutes
from historical_public_inputs import kline_day, oi_day
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore
from test_nov01_red_native_primary import END as START
from test_nov01_q_native_sweep import EXPECTED as ENTRY, PAIR, SYM, load

STOP_END=1793513160000
DAY=date(2026,11,1)
PINS={
    '1m':'b93fa1c1cdd2abc991c785bfb247a1e5a893fca5a2e3f93a06b38eb27079fc80',
    '1h':'cac38638b6998f6ed3682aec0cde7ddb71df372cefac46b6445579aacb8b4a63',
    'metrics':'01f355fb888e380e0f5f044b8b2eb71ca7df3f580bb3e361d563f56cc50bdec2',
}
# Filtered from the archived official funding receipt SHA-256
# 45083f876b0ad26bc95ba5bf4af417e845372d693e653ba7bf51a9eb769ff78f.
# fundingTime
# can differ from a rounded UTC hour by milliseconds. Values kept as Decimal.
FUNDING=(
    (1793498400000,'-.00084339','.03142'),
    (1793502000002,'-.0006839','.03084164'),
    (1793505600001,'-.00069171','.03097'),
    (1793509200001,'-.00054243','.03072913'),
    (1793512800000,'-.00056228','.0308347'),
)


def official(channel):
    body, pin=load(channel,DAY)
    assert pin==PINS[channel], ('C11_Q_PREPOWR_ARCHIVE_DRIFT',channel)
    return (ClosedBar(t,e,*map(float,values)) for t,e,*values in kline_day(body,pin,SYM,channel,DAY)
            if START<e<=STOP_END)


def advance_q(bot,store,trade,start,stop):
    from freqtrade.persistence import Trade
    seen_order=tuple(o.order_id for o in trade.orders)
    assert len(seen_order)==1 and trade.is_open
    assert trade.pair==PAIR and trade.amount==48968. and trade.open_rate==.03157
    assert trade.initial_stop_loss==.02968
    saved=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()
    actual=Holding.restore(saved[0]).old.last_E if saved else None
    assert actual==start, ('C11_Q_PREPOWR_PREVIOUS_NATIVE_HOLD_NOT_PERSISTED',start,actual)
    minutes=tuple(r for r in official('1m') if start<r.received_ms<=stop)
    hours={r.received_ms:r for r in official('1h')}
    assert tuple(r.received_ms for r in minutes)==tuple(range(start+MINUTE,stop+MINUTE,MINUTE))
    body, pin=load('metrics',DAY)
    assert pin==PINS['metrics'], 'C11_Q_PREPOWR_METRICS_PIN_DRIFT'
    quantities=tuple(oi_day(body,pin,SYM,DAY,quantity=True))
    observer=ObserverStore(':memory:')
    try:
        runtime=RuntimeRouteEvidence(N(weak=observer.weak_quantity_pair))
        assert not observer.weak_quantity_pair(SYM,ENTRY+60*MINUTE)
        witness=iter((t,q) for t,q in quantities if ENTRY<=t<STOP_END)
        pending=next(witness,None)
        for minute in minutes:
            e=minute.received_ms
            while pending is not None and pending[0]+FIVE-1<=e:
                t,q=pending
                # Archived availability proxy at the end of its observation
                # bucket, not an invented earlier live receipt.
                observer.quantity(SYM,t,t,t+FIVE-1,
                                  dict(symbol=SYM,timestamp=t,sumOpenInterest=str(q)))
                pending=next(witness,None)
            state=replay_minute(bot,store,trade,runtime,minute,hours)
    finally:
        observer.db.close()
    assert trade in Trade.get_open_trades() and tuple(o.order_id for o in trade.orders)==seen_order, (
        'C11_Q_PREPOWR_BAR_TOUCH_IMPROPERLY_WRITTEN_AS_FILL')
    return state


def settle_q_after_rsr(bot,store,trade):
    from freqtrade.enums import ExitType
    from freqtrade.persistence import Order, Trade

    before={t.pair:t for t in Trade.get_open_trades()}
    state=bot._ci_prospective_wallet
    has_red=state['red'] is not None
    red_set={'RED/USDT:USDT'} if has_red else set()
    assert set(before)==({PAIR}|red_set) and before[PAIR] is trade
    assert bot.entry_journal.owns(trade) and trade.initial_stop_loss==trade.stop_loss==.02968
    trade_id=trade.id
    one=tuple(r for r in official('1m') if r.received_ms==STOP_END)
    assert len(one)==1 and one[0].op==.03051 and one[0].low==.02777
    active=STOP_END-MINUTE
    at=active+20_000
    assert one[0].low<=trade.initial_stop_loss<one[0].op
    assert not store.range(SYM,MINUTE,active,STOP_END,at), 'C11_Q_STOP_SAW_FUTURE_OHLC'
    saved=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade_id,)).fetchone()
    assert saved is not None and Holding.restore(saved[0]).old.last_E==active
    quantity=Decimal('48968')
    reference_price=Decimal('.02968')
    entry_price=Decimal('.03157')
    fees=quantity*(reference_price+entry_price)*Decimal('.0005')
    assert all(ENTRY<t<STOP_END for t,_,_ in FUNDING)
    funding=-quantity*sum(Decimal(rate)*Decimal(mark) for _,rate,mark in FUNDING)
    reference_net=quantity*(reference_price-entry_price)-fees+funding
    assert isclose(float(funding),5.044698402866767,abs_tol=1e-10)
    assert reference_net.quantize(Decimal('.00000001'))==Decimal('-89.00446660')
    # This is the original benchmark threshold, not a captured L2 quote.
    # The isolated paper simulator supplies it only during the witnessed minute.
    price=float(reference_price)
    clock=datetime.fromtimestamp(at/1000,timezone.utc)
    evidence=[]
    ex=bot.exchange
    def book(pair,limit):
        assert (pair,limit)==(PAIR,20)
        evidence.append('paper_book_proxy')
        return {'symbol':pair,'timestamp':at,'bids':[[price,2*trade.amount]],
                'asks':[[price+.00001,trade.amount]]}
    def funding_fees(**kw):
        assert (kw['pair'],kw['amount'],kw['is_short'])==(PAIR,trade.amount,False)
        assert ENTRY<=int(kw['open_date'].timestamp()*1000)<FUNDING[0][0]
        evidence.append('archive_funding')
        return float(funding)
    with patch('time.time_ns',return_value=at*1_000_000), \
         patch('freqtrade.freqtradebot.datetime',wraps=datetime) as ft_clock, \
         patch('freqtrade.exchange.exchange.dt_now',return_value=clock), \
         patch('freqtrade.persistence.trade_model.dt_ts',return_value=at), \
         patch.object(ex,'fetch_l2_order_book',side_effect=book), \
         patch.object(ex,'get_funding_fees',side_effect=funding_fees):
        ft_clock.now.return_value=clock
        def decision(rate):
            return bot.strategy.ft_stoploss_reached(rate,trade,clock,trade.calc_profit_ratio(rate),0.)
        assert decision(one[0].op).exit_type==ExitType.NONE, 'C11_Q_OPEN_PRICE_INCORRECTLY_STOPS'
        check=decision(price)
        assert check.exit_type==ExitType.STOP_LOSS, ('C11_Q_NATIVE_HARD_STOP_NOT_TRIGGERED',check.exit_type)
        assert bot.execute_trade_exit(trade,price,check), 'C11_Q_NATIVE_STOP_DISPATCH_REFUSED'
    Trade.session.remove()
    closed=Trade.session.get(Trade,trade_id)
    sells=[o for o in closed.orders if o.ft_order_side=='sell']
    assert len(sells)==1
    sell=sells[0]
    actual=(closed.is_open,closed.exit_reason,closed.close_rate,sell.order_type,sell.status,sell.safe_filled)
    assert actual==(False,'stop_loss',price,'market','closed',float(quantity)), (
        'C11_Q_NATIVE_STOP_SQL_DIVERGENCE',actual,evidence)
    assert evidence==['archive_funding','paper_book_proxy'],evidence
    assert isclose(closed.funding_fees,float(funding),abs_tol=1e-10)
    assert isclose(closed.close_profit_abs,float(reference_net),abs_tol=1e-8)
    assert bot.policy.reconcile_restart(bot), 'C11_Q_NATIVE_STOP_SLOT_RECONCILE_FAILED'
    assert bot.slots.active==({'REDUSDT':(0,1793502900000)} if has_red else {})
    assert bot.slots.slots.tags==state['red_expected_tag']
    assert Order.session.query(Order).count()==6+has_red and {t.pair for t in Trade.get_open_trades()}==red_set
    bot.wallets.update()
    total=bot.wallets.get_total_stake_amount()
    free=bot.wallets.get_available_stake_amount()
    expected_total=state['realized_before_rsr']+state['rsr_net']+reference_net.quantize(Decimal('.00000001'))
    expected_free=expected_total-(state['red'][1] if has_red else Decimal(0))
    state['before_powr']=(expected_total,expected_free)
    assert isclose(total,float(expected_total),abs_tol=1e-8) and isclose(free,float(expected_free),abs_tol=1e-8), (
        'C11_Q_PREPOWR_REALIZED_WALLET_DIVERGENCE',total,free)
    print('C11_Q_RSR_NATIVE_STOP_SETTLED_PREPOWR',STOP_END,actual,closed.close_profit_abs,
          total,free,'historical_threshold_proxy',flush=True)
    from nov01_powr_same_wallet import continue_powr
    continue_powr(bot,store)

def replay_minute(bot,store,trade,runtime,minute,hours):
    e=minute.received_ms
    now=e+1000
    store.record(SYM,MINUTE,(minute,))
    for width in (FIVE,QUARTER):
        if e%width==0 and not store.range(SYM,width,e-width,e,now):
            projected=project_closed_minutes(store,SYM,width,e-width,e,now)
            assert len(projected)==1, ('C11_Q_PREPOWR_CAUSAL_AGGREGATE_GAP',e,width)
            store.record(SYM,width,projected)
    if e in hours:
        store.record(SYM,HOUR,(hours[e],))
    with patch('time.time_ns',return_value=now*1_000_000):
        result=runtime.exit(bot,trade,e)
    current=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()
    assert current is not None
    state=Holding.restore(current[0])
    assert e<STOP_END and result is not None and state.old.last_E==e and not state.blocked, (
        'C11_Q_PREPOWR_FIRST_PREMATURE_NATIVE_HOLD',e,state.blocked)
    return state
