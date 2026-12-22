"""Compare archived RED sizing and native ledger on the existing Q/RED wallet."""
from datetime import datetime, timezone
from decimal import Decimal
from math import isclose
from types import SimpleNamespace as N
from unittest.mock import patch

from pandas import DataFrame, to_datetime
from causal_bars import FIVE, HOUR, MINUTE, QUARTER
from closed_minute_basis import project_closed_minutes
from entry_verdict_receipt import ADMISSION
from test_nov01_red_native_primary import END, LISTING, PAIR, SYMBOL, RECENT, rows

# Original normalized metadata receipt d8a6bee4d078554da0aeac67ae608e22e5520adb7adc47a8c665ca9d38c25d1c.
TIERS=((0,5000,50,.015,0),(5000,10000,25,.02,25),(10000,25000,20,.025,75),
    (25000,62500,10,.05,700),(62500,125000,5,.1,3825),(125000,250000,4,.125,6950),
    (250000,500000,3,.1667,17375),(500000,7500000,2,.25,59025),
    (7500000,12500000,1,.5,1934025))
EXPECTED=(1808.,49.97312,.1382,5.,.13)
TAG=('AKEUSDT',1793474100000,1793484960000)


def enter_red(bot,store,ready):
    from freqtrade.exchange import Exchange
    from freqtrade.persistence import Order,Trade

    assert bot.entry_journal.pending_sweep is None and bot._sweep_offer is None, (
        'C11_RED_PREVIOUS_SWEEP_SCOPE_NOT_RELEASED')
    now=END+1000
    primary,state,ratio=ready
    store.record(SYMBOL,FIVE,rows('5m',RECENT,lower=END-45*MINUTE))
    store.record(SYMBOL,QUARTER,rows('15m',RECENT,lower=END-45*MINUTE))
    hour_end=END//HOUR*HOUR
    hours=rows('1h',RECENT,lower=hour_end-2*HOUR,end=hour_end)
    assert tuple(r.received_ms for r in hours)==(hour_end-HOUR,hour_end)
    store.record(SYMBOL,HOUR,hours)
    ex=bot.exchange
    ex._markets[PAIR]=dict(id=SYMBOL,symbol=PAIR,active=True,linear=True,swap=True,
        settle='USDT',quote='USDT',base='RED',contractSize=1.,
        precision={'amount':1.,'price':0.0001},limits={'cost':{'max':None}},
        info={'onboardDate':LISTING,'filters':[
            dict(filterType=k,stepSize='1',minQty='1',maxQty='6000000')
            for k in ('LOT_SIZE','MARKET_LOT_SIZE')]+[
            dict(filterType='PRICE_FILTER',tickSize='0.0001'),
            dict(filterType='MIN_NOTIONAL',notional='5')]})
    ex._leverage_tiers[PAIR]=[
        dict(minNotional=a,maxNotional=b,maxLeverage=c,maintenanceMarginRate=d,maintAmt=e)
        for a,b,c,d,e in TIERS]
    ex.price_to_precision=lambda pair,v,**_:round(v,4 if pair==PAIR else (6 if pair.startswith("RSR/") else 5))
    ex.get_pair_base_currency=lambda pair:pair.split('/')[0]
    ex.get_max_leverage=lambda *_:50.
    ex.get_liquidation_price=lambda *_a,**_k:.112243654822
    clock=datetime.fromtimestamp(now/1000,timezone.utc)
    candidate=N(symbol=SYMBOL,pair=PAIR,generation=20,rank=1,ratio=ratio,
                received_at=clock.isoformat(),expires_ns=61_000_000_000)
    bot.feed=N(candidate=lambda p:candidate if p==PAIR else None)
    bot.observed_ranked=lambda f:f is candidate
    bot.strategy.primary_inputs=bot.primary_inputs
    bot.strategy.capture_primary_clock=bot.capture_primary_clock

    def hour(params):
        assert (params['symbol'],params['interval'],params['endTime'])==(SYMBOL,'1h',hour_end-1)
        return [[r.open_ms,str(r.op),str(r.high),str(r.low),str(r.close),
                 str(r.volume),r.received_ms-1,str(r.quote)] for r in hours]

    def book(_exchange,pair,limit):
        assert (pair,limit)==(PAIR,20)
        # Controlled paper L2 fixture anchored to independently proven archive close.
        return {'symbol':pair,'timestamp':now,'asks':[[.1382,2_000_000.]],
                'bids':[[.1381,100.]]}

    ex._api.fapiPublicGetKlines=hour
    # NW15 returns a close-only projection; the analyzed frame requires
    # the full OHLCV selected under the identical retained-store authority.
    candles=primary[0]
    prefix=store.strategy_quarters(SYMBOL,candles[0].open_ms,END-QUARTER,now,terminal_end=END)
    terminal=project_closed_minutes(store,SYMBOL,QUARTER,END-QUARTER,END,now)
    history=(*prefix,*terminal)
    assert tuple((r.open_ms,r.close,r.received_ms) for r in history)==tuple(
        (c.open_ms,c.close,c.observed_ms) for c in candles), (
        'C11_RED_NATIVE_ANALYZED_FRAME_SOURCE_MISMATCH',len(history),len(candles))
    frame=DataFrame([dict(date=to_datetime(r.open_ms,unit='ms',utc=True),open=r.op,
                          high=r.high,low=r.low,close=r.close,volume=r.volume)
                     for r in history])
    assert len(frame)>=2 and frame.iloc[-1].close==.1382
    trace=dict(pair=PAIR,end=None,reason=None,attempted=False)
    token=ADMISSION.set(trace)
    try:
        with patch('time.time_ns',return_value=now*1_000_000), \
             patch('time.monotonic_ns',return_value=1), \
             patch('freqtrade.freqtradebot.datetime',wraps=datetime) as ft_clock, \
             patch('freqtrade.exchange.exchange.dt_now',return_value=clock), \
             patch('freqtrade.strategy.interface.dt_now',return_value=clock), \
             patch('freqtrade.persistence.trade_model.dt_ts',return_value=now), \
             patch.object(Exchange,'fetch_l2_order_book',book), \
             patch('standalone_policy.readiness',return_value=(primary,state)):
            # Present the already verified raw-store receipt at the data seam,
            # not a positive decision. Process the installed callback and plan.
            ft_clock.now.return_value=clock
            analyzed=bot.strategy.populate_entry_trend(frame,{'pair':PAIR})
            direction,tag=bot.strategy.get_entry_signal(PAIR,'15m',analyzed)
            assert direction and tag=='c11_primary' and trace.get('primary_receipt'), (
                'C11_RED_NATIVE_ANALYZED_CALLBACK_DIVERGENCE',direction,tag,trace.get('reason'))
            # Read first matching input/plan facts before any committed order.
            facts,_=bot.entry_inputs(PAIR)
            assert facts is not None, ('C11_RED_NATIVE_PRIMARY_FACTS_UNAVAILABLE',trace.get('reason'))
            print('C11_RED_NATIVE_PRIMARY_PLAN_FACTS', facts.wallet,facts.free,facts.q5,facts.q1h,
                  facts.structure40,facts.reduce_to_half,
                  [(p.pair,p.mark,p.stop()) for p in facts.incumbent],flush=True)
            from nov01_rsr_same_wallet import EXPECTED as ARCHIVED_RSR, prospective_reference
            state=bot._ci_prospective_wallet
            rsr=next(p for p in facts.incumbent if p.pair=='RSR/USDT:USDT')
            assert rsr.quantity==float(state['rsr'][0])
            expected_free=Decimal('445.95834065')-(state['rsr'][1]-Decimal(str(ARCHIVED_RSR[1])))
            assert isclose(facts.wallet,float(state['realized_before_rsr']),abs_tol=.000001) and isclose(
                facts.free,float(expected_free),abs_tol=.000001)
            proposed,reference_reason=prospective_reference(facts)
            called=bot.execute_entry(PAIR,bot.wallets.get_trade_stake_amount(PAIR,3),enter_tag=tag)
            assert called==(proposed is not None), ('C11_RED_PROSPECTIVE_NATIVE_RISK_MISMATCH',
                reference_reason,trace.get('reason'))
            state['red']=proposed
            state['red_expected_tag']={} if proposed is not None else {0:TAG}
            state['red_risk_reason']=reference_reason

    finally:
        ADMISSION.reset(token)
    current={t.pair:t for t in Trade.get_open_trades()}
    if not called:
        assert set(current)=={'Q/USDT:USDT','RSR/USDT:USDT'}
        assert Order.session.query(Order).count()==4
        assert bot.slots.slots.tags==state['red_expected_tag']
        assert not bot.slots.slots.audit[-1]['actual_quantity_accepted']
        print('C11_RED_PROSPECTIVE_ORIGINAL_RISK_RETAINED',reference_reason,trace.get('reason'),flush=True)
    else:
        assert set(current)=={PAIR,'Q/USDT:USDT','RSR/USDT:USDT'}
        check_red_fill(bot,current[PAIR],state,Order)
    from nov01_rsr_native_exit import ACTIVE, continue_rsr_exit
    from nov01_q_rsr_settlement import START, STOP_END, advance_q, settle_q_after_rsr
    q_trade=current['Q/USDT:USDT']
    advance_q(bot,store,q_trade,START,ACTIVE)
    continue_rsr_exit(bot,store)
    q_trade=next(t for t in Trade.get_open_trades() if t.pair=='Q/USDT:USDT')
    advance_q(bot,store,q_trade,ACTIVE,STOP_END-MINUTE)
    settle_q_after_rsr(bot,store,q_trade)


def check_red_fill(bot,opened,state,Order):
    actual=(opened.amount,opened.stake_amount,opened.open_rate,opened.leverage,opened.initial_stop_loss)
    expected=tuple(map(float,bot._ci_prospective_wallet['red']))
    assert (actual[0],*actual[2:])==(expected[0],*expected[2:]) and isclose(actual[1],expected[1],abs_tol=1e-10), (
        'C11_RED_NATIVE_PRIMARY_PROSPECTIVE_DIVERGENCE','expected',expected,'actual',actual)
    (order,)=opened.orders
    receipt=bot.entry_journal.paper_buy_receipt(PAIR,END,order.order_id)
    assert order.status=='closed' and receipt is not None and receipt[:3]==(.1382,)*3
    assert Order.session.query(Order).count()==5
    assert bot.slots.active.get(SYMBOL)==(0,END), ('C11_RED_NATIVE_SLOT_DIVERGENCE',bot.slots.active)
    print('C11_RED_SAME_NATIVE_WALLET_PRIMARY_FILLED_PERSISTED',END,actual,flush=True)
    audit=bot.slots.slots.audit[-1]
    assert (audit['slot'],audit['group'],audit['origin'],audit['actual_quantity_accepted'])==(
        0,'TAGGED_QUOTE_EXPANSION',TAG,True), ('C11_RED_ORIGINAL_SLOT_POLICY_DRIFT',audit)
    assert not bot.slots.slots.tags
