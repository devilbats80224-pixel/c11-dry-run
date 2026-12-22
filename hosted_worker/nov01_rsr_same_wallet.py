"""Compare archived RSR sizing and native ledger on the existing Q wallet."""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN
from math import isclose
from types import SimpleNamespace as N
from unittest.mock import patch

from pandas import DataFrame, to_datetime
from causal_bars import FIVE, HOUR, MINUTE, QUARTER
from closed_minute_basis import project_closed_minutes
from entry_verdict_receipt import ADMISSION
from test_nov01_rsr_native_primary import END, LISTING, PAIR, SYMBOL, RECENT, derive, rows

# Original normalized metadata receipt d8a6bee4d078554da0aeac67ae608e22e5520adb7adc47a8c665ca9d38c25d1c.
TIERS=((0,5000,75,.01,0),(5000,10000,50,.015,25),(10000,25000,25,.02,75),
       (25000,50000,20,.025,200),(50000,125000,10,.05,1450),(125000,250000,5,.1,7700),
       (250000,500000,4,.125,13950),(500000,1000000,3,.1667,34800),
       (1000000,7500000,2,.25,118100),(7500000,12500000,1,.5,1993100))
EXPECTED=(715999.,219.095694,.00153,5.,.001439)


def prospective_reference(facts):
    """Independent Decimal reference for the replay's original wallet and book-risk rules."""
    def d(x):
        return Decimal(str(x))

    px, tick, lot = map(d, (facts.price,facts.meta['tick'],facts.meta['lot']))
    wallet, free = map(d, (facts.wallet,facts.free))
    if not facts.atr_entry_source_known or len(facts.incumbent)>=3 or free<=0:
        return None, 'INPUT_OR_MARGIN'
    floor = (px*d('.94')/tick).to_integral_value(rounding=ROUND_CEILING)*tick
    fee, factor = d('.0005'), d('1.05')+tick/px
    bracket = max(d(tier['maxNotional']) for tier in facts.tiers if tier['maxLeverage']>=5)
    cap_qty = d(facts.meta['maxqty'])
    venue_max = d(facts.meta['maxcost'])
    # These fixture cases never depend on the native minimum-stake upward reserve.
    min_qty = max(lot,d(facts.meta['minqty']))
    min_notional = d(facts.meta['minnotional'])
    def lots(q):
        return max(d(0),(q/lot).to_integral_value(rounding=ROUND_DOWN)*lot)
    def pnl(p, price):
        q,entry,funding=map(d,(p.quantity,p.entry,p.funding))
        return (q*(price-entry)-fee*q*(price+entry)+funding).quantize(d('.00000001'))
    def stop(p):
        mark = d(p.mark)
        return max(d(p.initial_stop),*(x for x in (d(p.passed_stage),
                   d(p.atr_published) if p.atr_armed else d(0),d(p.initial_stop)) if x<mark))
    marks=[pnl(p,d(p.mark)) for p in facts.incumbent]
    if len(marks)==2 and all(n<0 for n in marks):
        return None, 'TWO_LOSING_INCUMBENTS'
    bonus=bool(facts.structure40 and facts.incumbent
               and all(pnl(p,stop(p))>=0 for p in facts.incumbent))
    budget=wallet*d('1.2') if bonus else wallet

    def capacity(balance, maximum):
        notional=min(min(budget/3,balance)/factor*5,bracket,maximum*px,venue_max)
        # Venue feasibility also includes the strategy wallet simulation reserve.
        return lots(notional/px)
    q=capacity(free,cap_qty)
    if facts.reduce_to_half and q>0:
        q=capacity(min(free,q*px/10),cap_qty)
    if len(marks)==2 and q>0:
        nav=wallet+sum(marks)
        losses=sum(max(d(0),(d(p.mark)-stop(p))*(1-fee))*d(p.quantity) for p in facts.incumbent)
        unit=(px-floor)+(px+floor)*fee
        residual=d('.20')*nav-losses
        limited=lots(min(q,residual/unit))
        if limited<q:
            q=capacity(free,min(cap_qty,limited))
    if q<min_qty or q*px<min_notional or q*px/5>free:
        return None,'ORIGINAL_BOOK_OR_EXCHANGE_FLOOR'
    return (q,q*px/5,px,d(5),floor),'PROSPECTIVE_PLAN'


def realized_reference(quantity,entry,exit_price, funding='0'):
    q, entry, exit_price, funding = map(lambda v:Decimal(str(v)),(quantity,entry,exit_price,funding))
    return (q*(exit_price-entry)-q*(entry+exit_price)*Decimal('.0005')+funding).quantize(Decimal('.00000001'))


def enter_rsr(bot,store):
    from freqtrade.exchange import Exchange
    from freqtrade.persistence import Order,Trade

    assert bot.entry_journal.pending_sweep is None and bot._sweep_offer is None, (
        'C11_RSR_PREVIOUS_SWEEP_SCOPE_NOT_RELEASED')
    now=END+1000
    primary,state,ratio=derive(store)
    store.record(SYMBOL,FIVE,rows('5m',RECENT,lower=END-45*MINUTE))
    store.record(SYMBOL,QUARTER,rows('15m',RECENT,lower=END-45*MINUTE))
    hours=rows('1h',RECENT,lower=END-2*HOUR)
    store.record(SYMBOL,HOUR,hours)
    ex=bot.exchange
    ex._markets[PAIR]=dict(id=SYMBOL,symbol=PAIR,active=True,linear=True,swap=True,
        settle='USDT',quote='USDT',base='RSR',contractSize=1.,
        precision={'amount':1.,'price':.000001},limits={'cost':{'max':None}},
        info={'onboardDate':LISTING,'filters':[
            dict(filterType=k,stepSize='1',minQty='1',maxQty='500000000')
            for k in ('LOT_SIZE','MARKET_LOT_SIZE')]+[
            dict(filterType='PRICE_FILTER',tickSize='0.000001'),
            dict(filterType='MIN_NOTIONAL',notional='5')]})
    ex._leverage_tiers[PAIR]=[
        dict(minNotional=a,maxNotional=b,maxLeverage=c,maintenanceMarginRate=d,maintAmt=e)
        for a,b,c,d,e in TIERS]
    ex.price_to_precision=lambda pair,v,**_:round(v,6 if pair==PAIR else 5)
    ex.get_pair_base_currency=lambda pair:'RSR' if pair==PAIR else 'Q'
    ex.get_max_leverage=lambda *_:75.
    ex.get_liquidation_price=lambda *_a,**_k:.00123636
    clock=datetime.fromtimestamp(now/1000,timezone.utc)
    candidate=N(symbol=SYMBOL,pair=PAIR,generation=19,rank=1,ratio=ratio,
                received_at=clock.isoformat(),expires_ns=61_000_000_000)
    bot.feed=N(candidate=lambda p:candidate if p==PAIR else None)
    bot.observed_ranked=lambda f:f is candidate
    bot.strategy.primary_inputs=bot.primary_inputs
    bot.strategy.capture_primary_clock=bot.capture_primary_clock

    def hour(params):
        assert (params['symbol'],params['interval'],params['endTime'])==(SYMBOL,'1h',END-1)
        return [[r.open_ms,str(r.op),str(r.high),str(r.low),str(r.close),
                 str(r.volume),r.received_ms-1,str(r.quote)] for r in hours]

    def book(_exchange,pair,limit):
        assert (pair,limit)==(PAIR,20)
        # Controlled paper L2 fixture anchored to independently proven archive close.
        return {'symbol':pair,'timestamp':now,'asks':[[.00153,2_000_000.]],
                'bids':[[.001529,100.]]}

    ex._api.fapiPublicGetKlines=hour
    # NW15 returns a close-only projection; the analyzed frame requires
    # the full OHLCV selected under the identical retained-store authority.
    candles=primary[0]
    prefix=store.strategy_quarters(SYMBOL,candles[0].open_ms,END-QUARTER,now,terminal_end=END)
    terminal=project_closed_minutes(store,SYMBOL,QUARTER,END-QUARTER,END,now)
    history=(*prefix,*terminal)
    assert tuple((r.open_ms,r.close,r.received_ms) for r in history)==tuple(
        (c.open_ms,c.close,c.observed_ms) for c in candles), (
        'C11_RSR_NATIVE_ANALYZED_FRAME_SOURCE_MISMATCH',len(history),len(candles))
    frame=DataFrame([dict(date=to_datetime(r.open_ms,unit='ms',utc=True),open=r.op,
                          high=r.high,low=r.low,close=r.close,volume=r.volume)
                     for r in history])
    assert len(frame)>=2 and frame.iloc[-1].close==.00153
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
                'C11_RSR_NATIVE_ANALYZED_CALLBACK_DIVERGENCE',direction,tag,trace.get('reason'))
            # Read first matching input/plan facts before any committed order.
            facts,_=bot.entry_inputs(PAIR)
            assert facts is not None, ('C11_RSR_NATIVE_PRIMARY_FACTS_UNAVAILABLE',trace.get('reason'))
            print('C11_RSR_NATIVE_PRIMARY_PLAN_FACTS', facts.wallet,facts.free,facts.q5,facts.q1h,
                  facts.structure40,facts.reduce_to_half,
                  [(p.pair,p.mark,p.stop()) for p in facts.incumbent],flush=True)
            assert isclose(facts.wallet,974.23798665,abs_tol=.000001) and isclose(
                facts.free,665.05403465,abs_tol=.000001)
            proposed,reason=prospective_reference(facts)
            assert reason=='PROSPECTIVE_PLAN' and tuple(map(float,proposed))==(1010096.,309.089376,.00153,5.,.001439)
            assert facts.q5==109547.862454 and facts.q1h==1056282.38205
            historical_quantity=(Decimal(str(facts.q5)) * Decimal('.01') / Decimal(str(facts.price))).to_integral_value(rounding=ROUND_DOWN)
            assert historical_quantity==Decimal(str(EXPECTED[0]))
            assert Decimal(str(EXPECTED[1]))==historical_quantity*Decimal(str(facts.price))/5
            bot._ci_prospective_wallet = dict(rsr=proposed, realized_before_rsr=Decimal('974.23798665'))
            called=bot.execute_entry(PAIR,bot.wallets.get_trade_stake_amount(PAIR,3),enter_tag=tag)
    finally:
        ADMISSION.reset(token)
    assert called, ('C11_RSR_NATIVE_PRIMARY_ORDER_REFUSED',trace.get('reason'))
    current={t.pair:t for t in Trade.get_open_trades()}
    assert set(current)=={PAIR,'Q/USDT:USDT'}
    opened=current[PAIR]
    actual=(opened.amount,opened.stake_amount,opened.open_rate,opened.leverage,opened.initial_stop_loss)
    expected=tuple(map(float,bot._ci_prospective_wallet['rsr']))
    assert (actual[0],*actual[2:])==(expected[0],*expected[2:]) and isclose(actual[1],expected[1],abs_tol=1e-10), (
        'C11_RSR_NATIVE_PRIMARY_PROSPECTIVE_DIVERGENCE','expected',expected,'actual',actual)
    (order,)=opened.orders
    receipt=bot.entry_journal.paper_buy_receipt(PAIR,END,order.order_id)
    assert order.status=='closed' and receipt is not None and receipt[:3]==(.00153,)*3
    assert Order.session.query(Order).count()==4
    assert bot.slots.active.get(SYMBOL)==(2,END), ('C11_RSR_NATIVE_SLOT_DIVERGENCE',bot.slots.active)
    print('C11_RSR_SAME_NATIVE_WALLET_PRIMARY_FILLED_PERSISTED',END,actual,flush=True)
    from nov01_red_tagged_wallet import continue_at_red
    continue_at_red(bot,store)
