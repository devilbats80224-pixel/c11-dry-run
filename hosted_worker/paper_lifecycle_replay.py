"""Opt-in packaged Worker fixture; no live order or real account access."""
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from causal_bars import ClosedBar, HOUR, MINUTE
from entry_verdict_receipt import ADMISSION
from paper_lifecycle_receipts import require_local_lifecycle
from paper_lifecycle_tape import known_positive_inputs


def prove_paper_lifecycle(worker, policy, initial_wire, native_callbacks, pair,
                          end, clock, activate_fill):
    """Continue an acquired/committed Worker close through one genuine simulated fill."""
    from freqtrade.enums import CandleType
    from freqtrade.persistence import Trade
    from freqtrade.freqtradebot import FreqtradeBot
    import freqtrade.freqtradebot as ft_mod

    bot = worker.freqtrade
    assert isinstance(bot, FreqtradeBot) and bot.native_paper_exchange()
    assert not Trade.get_trades().all(), 'C11_LIFECYCLE_MUST_START_WITH_EMPTY_PAPER_LEDGER'
    exchange=bot.exchange
    market=exchange.markets[pair]
    symbol=market['id']
    reference,=policy.bars.range(symbol,MINUTE,end-MINUTE,end,clock[0])
    inputs, price=known_positive_inputs(symbol,end,clock[0],reference.close)
    assert price == reference.close
    ask = round(reference.close+.002,3)
    assert ask != reference.close

    # The native quote and risk functions use precision, leverage tiers and
    # ATR facts supplied by the fixture; not an alternate decision or fill.
    filters=[
        dict(filterType='LOT_SIZE',stepSize='0.001',minQty='0.001',maxQty='100000'),
        dict(filterType='MARKET_LOT_SIZE',stepSize='0.001',minQty='0.001',maxQty='100000'),
        dict(filterType='PRICE_FILTER',tickSize='0.001'),
        dict(filterType='MIN_NOTIONAL',notional='5')]
    tier=dict(minNotional=0,maxNotional=1000000,maintenanceMarginRate=.005,
              maxLeverage=20,maintAmt=0.,info={'cum':0})
    attrs=dict(E=end+MINUTE,known=True,observed_at_ms=end,
               loss_atr15=.10,guard_atr5=.10,guard_multiplier=2.,
               signed_er=.2,previous_signed_er=.2,
               source_at15=end,source_at5=end,source_er=end)
    current=clock[0]
    last_hour=end//HOUR*HOUR
    if not policy.bars.range(symbol,HOUR,last_hour-HOUR,last_hour,current):
        policy.bars.record(symbol,HOUR,(ClosedBar(last_hour-HOUR,last_hour,price,
                                  price*1.02,price*.98,price,1.e6,price*1.e6),))

    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            dt=datetime.fromtimestamp(clock[0]/1000,timezone.utc)
            return dt.replace(tzinfo=None) if tz is None else dt.astimezone(tz)

    with ExitStack() as overrides:
        overrides.enter_context(patch.dict(market['info'],{'filters':filters}))
        overrides.enter_context(patch.dict(exchange._leverage_tiers,{pair:[tier]}))
        overrides.enter_context(patch.object(ft_mod,'datetime',Clock))
        overrides.enter_context(patch.object(exchange,'get_funding_fees',return_value=0.))
        overrides.enter_context(patch.object(policy.facts.features,'read',return_value=attrs))
        # The synthetic exact-rule rebound is explicit test input. Do not
        # attribute a positive signal to the archived ordinary fixture.
        policy_inputs={k:v for k,v in inputs.items() if k not in ('bound_oi','as_of_ms')}
        overrides.enter_context(patch.object(policy,'primary_inputs',return_value=policy_inputs))
        frame,_=bot.dataprovider.get_analyzed_dataframe(pair,'15m')
        assert not frame.empty and int(frame.iloc[-1]['date'].timestamp()*1000)==end-900_000
        from C11NativePaperCandidate import C11NativePaperCandidate
        # The acquisition fixture has already consumed its real owner
        # callback for E. Replay the decision kernel on that verified
        # frame with a deterministic positive fixture; do not ask the
        # once-per-E owner wrapper to consume a second callback.
        with patch.object(bot.strategy,'primary_inputs',return_value=inputs):
            frame=C11NativePaperCandidate.populate_entry_trend(bot.strategy, frame.copy(),{'pair':pair})
        bot.dataprovider._set_cached_df(pair,'15m',frame,CandleType.FUTURES)
        analyzed=(pair,end,int(frame.iloc[-1]['enter_long']),frame.iloc[-1]['enter_tag'])
        assert analyzed[-2:]==(1,'c11_primary'), ('C11_LIFECYCLE_ORIGINAL_SIGNAL_NOT_KNOWN_POSITIVE',analyzed[-2:])

        # A cached previous close must leave current native state and the
        # authorizing quote untouched. This actual worker already proved 1m receipt.
        stale=ADMISSION.set(dict(pair=pair,end=end-900_000,reason=None,attempted=False))
        try:
            with patch.object(exchange._api,'fapiPublicGetTickerBookTicker',
                              side_effect=AssertionError('C11_STALE_SIGNAL_REQUESTED_NEW_QUOTE')):
                assert bot.execute_entry(pair,10.,price=price,enter_tag='c11_primary') is False
        finally:
            ADMISSION.reset(stale)
        from freqtrade.exchange import Exchange
        market_depth={'timestamp':clock[0], 'symbol':pair,
                      'asks':[[ask,.001],[ask+.005,100000.]], 'bids':[[price,100000.]]}
        with patch.object(Exchange,'fetch_l2_order_book',
                          return_value={**market_depth,'timestamp':clock[0]-2_001}):
            assert bot.create_trade(pair) is False, 'C11_LIFECYCLE_STALE_BOOK_ACCEPTED'
        assert not Trade.get_trades().all()

        requested=[]
        before_native_create=[]
        def depth_receipt(request_pair, limit):
            assert request_pair==pair
            requested.append(limit)
            return {**market_depth, 'asks':market_depth['asks'][:1]} if limit==20 else market_depth
        prior_create=type(exchange).create_order
        def witnessed_create(obj,*args,**kwargs):
            assert obj is exchange and kwargs.get('ordertype') == 'market' and kwargs.get('side') == 'buy'
            before_native_create.append(tuple(requested))
            return prior_create(obj,*args,**kwargs)
        with patch.object(Exchange,'fetch_l2_order_book',side_effect=depth_receipt), \
                patch.object(type(exchange),'create_order',witnessed_create):
            activate_fill[0]=True
            try:
                try:
                    assert bot.create_trade(pair), 'C11_LIFECYCLE_NATIVE_FILL_DID_NOT_COMPLETE'
                except KeyError as exc:
                    # This isolated fixture has no user records or secrets.
                    # Publish only the source/line of a missing metadata key.
                    import traceback
                    frames=traceback.extract_tb(exc.__traceback__)
                    leaf=frames[-1]
                    metadata={'maintAmt','markPrice','timeInForce','contractSize','fees','timestamp'}
                    key=exc.args[0] if exc.args and isinstance(exc.args[0],str) and exc.args[0] in metadata else 'UNKNOWN'
                    raise AssertionError('C11_LIFECYCLE_NATIVE_METADATA_MISSING',
                          Path(leaf.filename).name,leaf.lineno,key) from exc
            finally:
                activate_fill[0]=False
        # The base Worker may read another quote after creation (for reporting
        # or normal protection). Require expansion before the one actual
        # market call, not that all downstream reads are the fill source.
        assert len(before_native_create)==1 and before_native_create[0]==(20,50), (
            'C11_LIFECYCLE_UNEXPECTED_DEPTH_FETCH',before_native_create)
        print('C11_LIFECYCLE_DEPTH_COUNTS',*before_native_create[0],len(requested),flush=True)
        trade,=Trade.get_open_trades()
        assert trade.open_rate > ask > price, ('C11_PAPER_MARKET_ORDER_DID_NOT_WALK_LEVELS',trade.open_rate,ask,price)
        assert not bot.create_trade(pair), 'C11_LIFECYCLE_DUPLICATE_NATIVE_BUY'
        campaign=policy.facts.campaign_entry(trade)
        assert campaign is not None, 'C11_LIFECYCLE_FILL_NOT_BOUND_TO_NATIVE_CAMPAIGN'
        clock[0]=end+MINUTE+500
        policy.bars.record(symbol, MINUTE, (ClosedBar(end,clock[0],price,
                     max(price,ask)*1.001,min(price,ask)*.999,ask,10_000,ask*10_000),))
        meta=(dict(tick=.001), (tier,))
        with patch.object(policy.facts,'market_meta',return_value=meta):
            danger=policy.facts._early(bot,trade,end+MINUTE,campaign)
        assert danger is not None, 'C11_LIFECYCLE_NO_EARLY_RISK_RESULT_AT_ACTUAL_FILL_PRICE'
        state,_=danger[0]
        assert state.entry == trade.open_rate and state.hard_stop == trade.initial_stop_loss
        event=(trade.id,end+MINUTE,state.entry)
        require_local_lifecycle(ledger=Path('/c11-paper/trades.c11.paper.sqlite'),
            pair=pair,symbol=symbol,end=end,actual_wire=initial_wire,
            committed={(symbol,end)},callbacks=native_callbacks,analyzed=analyzed,risk=event)
        assert policy.slots.paper_buy_receipt(pair,end,trade.orders[0].order_id)[:3]==(price,ask,trade.open_rate)
    print('C11_PACKAGED_PAPER_FILL_AND_FIRST_RISK_WITH_DIFFERENT_ASK')
