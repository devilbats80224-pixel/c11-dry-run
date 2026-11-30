"""Continue native filled Q through the historical old-stop touch, not an injected fill."""
from datetime import date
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
from nov01_q_hold_for_rsr import END as START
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


def continue_q_before_powr(bot,store,trade):
    from freqtrade.persistence import Trade
    seen_order=tuple(o.order_id for o in trade.orders)
    assert len(seen_order)==1 and trade.is_open
    assert trade.pair==PAIR and trade.amount==48968. and trade.open_rate==.03157
    assert trade.initial_stop_loss==.02968
    saved=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()
    assert saved is not None and Holding.restore(saved[0]).old.last_E==START, (
        'C11_Q_PREPOWR_PREVIOUS_NATIVE_HOLD_NOT_PERSISTED')
    minutes=tuple(official('1m'))
    hours={r.received_ms:r for r in official('1h')}
    assert tuple(r.received_ms for r in minutes)==tuple(range(START+MINUTE,STOP_END+MINUTE,MINUTE))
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
    quantity=Decimal('48968')
    reference_price=Decimal('.02968')
    entry_price=Decimal('.03157')
    fees=quantity*(reference_price+entry_price)*Decimal('.0005')
    assert all(ENTRY<t<STOP_END for t,_,_ in FUNDING)
    funding=-quantity*sum(Decimal(rate)*Decimal(mark) for _,rate,mark in FUNDING)
    reference_net=quantity*(reference_price-entry_price)-fees+funding
    assert isclose(float(funding),5.044698402866767,abs_tol=1e-10)
    assert reference_net.quantize(Decimal('.00000001'))==Decimal('-89.00446660')
    print('C11_Q_PREPOWR_NATIVE_OLD_STOP_TOUCH_NO_FAKE_FILL',STOP_END,state.blocked,
          str(reference_net.quantize(Decimal('.00000001'))),flush=True)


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
    if e<STOP_END:
        assert result is not None and state.old.last_E==e and not state.blocked, (
            'C11_Q_PREPOWR_FIRST_PREMATURE_NATIVE_HOLD',e,state.blocked)
    else:
        assert minute.op==.03051 and minute.low==.02777 and minute.low<=trade.initial_stop_loss<minute.op
        assert result is None and state.blocked=='UNSETTLED_OLD_STOP_INTRABAR', (
            'C11_Q_PREPOWR_ORIGINAL_STOP_NOT_WITNESSED',e,state.blocked)
    return state
