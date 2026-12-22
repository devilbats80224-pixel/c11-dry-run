"""Native LA paper order under a fresh isolated wallet.."""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
from math import isclose
from types import SimpleNamespace as N
from unittest.mock import patch

from pandas import DataFrame, to_datetime
from causal_bars import ClosedBar,FIVE, HOUR, MINUTE, QUARTER
from historical_public_inputs import kline_day
from closed_minute_basis import project_closed_minutes
from entry_verdict_receipt import ADMISSION
from test_nov01_la_native_primary import END, LISTING, PAIR, SYMBOL, RECENT, load

# Original normalized metadata receipt d8a6bee4d078554da0aeac67ae608e22e5520adb7adc47a8c665ca9d38c25d1c.
TIERS=((0,5000,25,.02,0),(5000,10000,20,.025,25),(10000,20000,10,.05,275),
       (20000,50000,5,.1,1275),(50000,100000,4,.125,2525),(100000,250000,3,.1667,6695),
       (250000,2500000,2,.25,27520),(2500000,5000000,1,.5,652520))
# Frozen historical capped controls; neither is overwritten by candidate proof.
ISOLATED=(4870.4,56.4284544,.05793,5.,.05446)
SAME_WALLET=(4870.4,56.4284544,.05793,5.,.05446)


def prospective_isolated_la(facts):
    """Separate public fixture arithmetic from the candidate sizing function."""
    d = lambda value: Decimal(str(value))
    price, tick, step = map(d, (facts.price, facts.meta['tick'], facts.meta['lot']))
    assert not facts.incumbent and not facts.reduce_to_half  # No book/half modifier.
    assert (price,tick,step)==(d('.05793'),d('.00001'),d('.1'))
    wallet, free = map(d,(facts.wallet,facts.free))
    eligible = max(d(tier['maxNotional']) for tier in facts.tiers if tier['maxLeverage']>=5)
    reserve = d('1.05') + tick/price
    cash = min(wallet/3,free)/reserve*5
    venue = min(eligible,d(facts.meta['maxqty'])*price)
    pre = min(cash,venue)
    lot = lambda notional: (notional/price/step).to_integral_value(rounding=ROUND_DOWN)*step
    old_q = lot(min(pre,d(facts.q5)*d('.01'),d(facts.q1h)*d('.0025')))
    assert (old_q,old_q*price/5)==tuple(map(d,ISOLATED[:2]))
    new_q = lot(pre)
    assert new_q*price>=d(facts.meta['minnotional']) and new_q>=d(facts.meta['minqty'])
    assert new_q*price/5 <= free
    assert (new_q,new_q*price/5)==(d('27395.8'),d('317.4077388'))
    return (float(new_q),float(new_q*price/5),*ISOLATED[2:])


def enter_la(bot,store,ready,*,isolated=True):
    from freqtrade.exchange import Exchange
    from freqtrade.persistence import Order,Trade

    assert bot.entry_journal.pending_sweep is None and bot._sweep_offer is None, (
        'C11_LA_PREVIOUS_SWEEP_SCOPE_NOT_RELEASED')
    now=END+1000
    primary,state,ratio=ready
    day=RECENT[-1]
    raw5=tuple(ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load('5m',day),SYMBOL,'5m',day)
               if END-45*MINUTE<=t and e<=END)
    assert len(raw5)==9 and raw5[-1].quote==28214.685787
    store.record(SYMBOL,FIVE,raw5)
    # Accepted retained quarters plus the actual 1m-derived terminal bar.
    terminal=project_closed_minutes(store,SYMBOL,QUARTER,END-QUARTER,END,now)
    assert terminal
    if not store.range(SYMBOL,QUARTER,END-QUARTER,END,now):
        store.record(SYMBOL,QUARTER,terminal)
    hour_end=END//HOUR*HOUR
    archive,pin=load('1h',day)
    hours=tuple(ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(archive,pin,SYMBOL,'1h',day)
                if hour_end-2*HOUR<=t and e<=hour_end)
    assert hours[-1].quote==125781.593231
    print('C11_NOV01_LA_LAST_CLOSED_HOUR_SOURCE',hour_end,pin,flush=True)
    assert tuple(r.received_ms for r in hours)==(hour_end-HOUR,hour_end)
    store.record(SYMBOL,HOUR,hours)
    ex=bot.exchange
    ex._markets[PAIR]=dict(id=SYMBOL,symbol=PAIR,active=True,linear=True,swap=True,
        settle='USDT',quote='USDT',base='LA',contractSize=1.,
        precision={'amount':.1,'price':0.00001},limits={'cost':{'max':None}},
        info={'onboardDate':LISTING,'filters':[
            dict(filterType=k,stepSize='0.1',minQty='0.1',maxQty='11000000')
            for k in ('LOT_SIZE','MARKET_LOT_SIZE')]+[
            dict(filterType='PRICE_FILTER',tickSize='0.00001'),
            dict(filterType='MIN_NOTIONAL',notional='5')]})
    ex._leverage_tiers[PAIR]=[
        dict(minNotional=a,maxNotional=b,maxLeverage=c,maintenanceMarginRate=d,maintAmt=e)
        for a,b,c,d,e in TIERS]
    ex.price_to_precision=lambda pair,v,**_:round(v,5 if pair==PAIR else (6 if pair.startswith("RSR/") else 5))
    ex.get_pair_base_currency=lambda pair:pair.split('/')[0]
    if not isolated:
        # Existing Q/RED/etc. tests use whole contracts. Bind the already
        # verified LA 0.1 lot only to LA; preserve all other market precision.
        prior_contract=ex.amount_to_contract_precision
        prior_amount=ex.amount_to_precision
        ex.amount_to_contract_precision=lambda pair,v:round(v,1) if pair==PAIR else prior_contract(pair,v)
        ex.amount_to_precision=lambda pair,v:round(v,1) if pair==PAIR else prior_amount(pair,v)
    ex.get_max_leverage=lambda *_:25.
    ex.get_liquidation_price=lambda *_a,**_k:.04729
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
        return {'symbol':pair,'timestamp':now,'asks':[[.05793,2_000_000.]],
                'bids':[[.05792,100.]]}

    ex._api.fapiPublicGetKlines=hour
    # NW15 returns a close-only projection; the analyzed frame requires
    # the full OHLCV selected under the identical retained-store authority.
    candles=primary[0]
    prefix=store.strategy_quarters(SYMBOL,candles[0].open_ms,END-QUARTER,now,terminal_end=END)
    terminal=project_closed_minutes(store,SYMBOL,QUARTER,END-QUARTER,END,now)
    history=(*prefix,*terminal)
    assert tuple((r.open_ms,r.close,r.received_ms) for r in history)==tuple(
        (c.open_ms,c.close,c.observed_ms) for c in candles), (
        'C11_LA_NATIVE_ANALYZED_FRAME_SOURCE_MISMATCH',len(history),len(candles))
    frame=DataFrame([dict(date=to_datetime(r.open_ms,unit='ms',utc=True),open=r.op,
                          high=r.high,low=r.low,close=r.close,volume=r.volume)
                     for r in history])
    assert len(frame)>=2 and frame.iloc[-1].close==.05793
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
                'C11_LA_NATIVE_ANALYZED_CALLBACK_DIVERGENCE',direction,tag,trace.get('reason'))
            # Read first matching input/plan facts before any committed order.
            facts,_=bot.entry_inputs(PAIR)
            assert facts is not None, ('C11_LA_NATIVE_PRIMARY_FACTS_UNAVAILABLE',trace.get('reason'))
            print('C11_LA_NATIVE_PRIMARY_PLAN_FACTS', facts.wallet,facts.free,facts.q5,facts.q1h,
                  facts.structure40,facts.reduce_to_half,
                  [(p.pair,p.mark,p.stop()) for p in facts.incumbent],flush=True)
            want=(1000.,1000.) if isolated else tuple(map(float,bot._ci_prospective_wallet['before_la']))
            assert all(isclose(n,w,abs_tol=.000001) for n,w in zip((facts.wallet,facts.free),want)), (
                'C11_NOV01_LA_WALLET_BASIS_MISMATCH',facts.wallet,facts.free,want)
            if isolated:
                expected=prospective_isolated_la(facts)
            else:
                from nov01_rsr_same_wallet import prospective_reference
                prospective,reason=prospective_reference(facts)
                assert reason=='PROSPECTIVE_PLAN' and prospective is not None
                assert tuple(map(float,prospective[2:]))==SAME_WALLET[2:]
                bot._ci_prospective_wallet['la']=prospective
                expected=tuple(map(float,prospective))
            called=bot.execute_entry(PAIR,bot.wallets.get_trade_stake_amount(PAIR,3),enter_tag=tag)
    finally:
        ADMISSION.reset(token)
    assert called, ('C11_LA_NATIVE_PRIMARY_ORDER_REFUSED',trace.get('reason'))
    current={t.pair:t for t in Trade.get_open_trades()}
    has_red=not isolated and bot._ci_prospective_wallet['red'] is not None
    assert set(current)==({PAIR,'RED/USDT:USDT'} if has_red else {PAIR})
    opened=current[PAIR]
    actual=(opened.amount,opened.stake_amount,opened.open_rate,opened.leverage,opened.initial_stop_loss)
    assert (actual[0],*actual[2:])==(expected[0],*expected[2:]) and isclose(actual[1],expected[1],abs_tol=1e-10), ('C11_LA_NATIVE_PRIMARY_ARCHIVE_DIVERGENCE','expected',expected,'actual',actual)
    (order,)=opened.orders
    receipt=bot.entry_journal.paper_buy_receipt(PAIR,END,order.order_id)
    assert order.status=='closed' and receipt is not None and receipt[:3]==(.05793,)*3
    assert Order.session.query(Order).count()==(1 if isolated else 9+has_red)
    assert bot.slots.active.get(SYMBOL)==((0 if isolated else 1),END), ('C11_LA_NATIVE_SLOT_DIVERGENCE',bot.slots.active)
    print('C11_NOV01_LA_NATIVE_PRIMARY_FILLED_PERSISTED',END,actual,'isolated_blank_wallet' if isolated else 'historical_same_wallet',flush=True)
    return opened


def isolated_la(store,ready):
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from ccxt import TICK_SIZE
    from freqtrade.enums import MarginMode, TradingMode
    from freqtrade.persistence import init_db,Trade,Order
    from freqtrade.wallets import Wallets
    from c11_native_rules import archived_buffered_liquidation
    from c11_paper_exchange import C11PaperExchange
    from C11NativePaperCandidate import C11NativePaperCandidate
    from native_candles import NativeCandles
    from native_worker import PaperBot, config_for
    from runtime_facts import NativeEvidence
    from standalone_policy import StandalonePolicy,market_meta

    cfg=config_for(1000.,[PAIR])
    cfg['amend_last_stake_amount']=False
    ex=object.__new__(C11PaperExchange)
    ex._config=cfg
    ex._is_demo_trading=False
    ex.trading_mode=TradingMode.FUTURES
    ex.margin_mode=MarginMode.ISOLATED
    ex._exchange_ws=None
    ex._api_async=None
    ex._dry_run_open_orders={}
    ex._markets={}
    ex._leverage_tiers={}
    ex._api=N(id='binance',name='Binance',precisionMode=TICK_SIZE)
    ex.get_proxy_coin=lambda:'USDT'
    ex.exchange_has=lambda _:True
    ex.get_option=lambda _k,default=None:default
    ex.amount_to_contract_precision=lambda _p,v:round(v,1)
    ex.amount_to_precision=lambda _p,v:round(v,1)
    ex._amount_to_contracts=lambda _p,v:v
    ex._contracts_to_amount=lambda _p,v:v
    ex.get_fee=lambda *_a,**_k:.0005
    ex.get_pair_quote_currency=lambda _p:'USDT'
    ex.get_min_pair_stake_amount=lambda *_:1.
    ex.get_max_pair_stake_amount=lambda *_:1000.
    ex.get_funding_fees=lambda **_:0.
    ex.add_dry_order_fee=lambda _p,o,_m:{**o,'fee':dict(cost=o['cost']*.0005,currency='USDT',rate=.0005)}
    bot=object.__new__(PaperBot)
    bot.config=cfg
    bot.exchange=ex
    bot.trading_mode=TradingMode.FUTURES
    bot.margin_mode=MarginMode.ISOLATED
    bot.strategy=C11NativePaperCandidate(cfg)
    bot.buffered_liquidation=archived_buffered_liquidation
    bot._notify_enter=lambda *_a,**_k:None
    bot._sweep_offer=None
    with TemporaryDirectory(prefix='c11-powr-native-blank-') as root:
        init_db('sqlite:///'+str(Path(root)/'trades.sqlite'))
        bot.policy=StandalonePolicy(Path(root))
        bot.policy.bars.db.close()
        bot.policy.bars=store
        bot.policy.candles=NativeCandles(store)
        bot.policy.facts=NativeEvidence(bot.policy,market_meta)
        bot.entry_journal=bot.slots=bot.policy.slots
        bot.entry_journal.ready=True
        bot.wallets=Wallets(cfg,ex)
        try:
            assert Trade.get_trades().all()==[] and Order.session.query(Order).count()==0
            enter_la(bot,store,ready)
        finally:
            Trade.session.remove()
            bot.entry_journal.db.close()
