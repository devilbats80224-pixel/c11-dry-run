"""Opt-in packaged Worker fixture; no live order or real account access."""
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import sqlite3
from unittest.mock import patch

from causal_bars import ClosedBar, HOUR, MINUTE
from entry_verdict_receipt import ADMISSION
from atr_component import ceil_tick
from paper_lifecycle_receipts import require_local_lifecycle
from paper_lifecycle_tape import known_positive_inputs


class SimulatedInterruption(BaseException):
    """Disposable fixture only; bypass ordinary failed-order cleanup."""


def durable_interruption(policy, pair, end):
    """Check SQLite from new connections, then stop without any cleanup."""
    ledger = Path('/c11-paper/trades.c11.paper.sqlite')
    journal_path = Path(policy.slots.db.execute('PRAGMA database_list').fetchone()[2]).resolve()
    assert journal_path == Path('/c11-paper/intents.sqlite')
    with sqlite3.connect(ledger.as_uri()+'?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        rows=db.execute(
            "SELECT o.status,o.filled,o.average,t.open_rate,t.initial_stop_loss "
            "FROM orders o JOIN trades t ON t.id=o.ft_trade_id "
            "WHERE t.pair=? AND o.ft_order_side='buy'", (pair,)).fetchall()
    assert len(rows)==1 and rows[0][0]=='closed' and rows[0][1]>0 and (
        0<rows[0][4]<rows[0][2]==rows[0][3]), 'C11_CRASH_NATIVE_FILL_NOT_DURABLE'
    with sqlite3.connect(journal_path.as_uri()+'?mode=ro', uri=True) as db:
        pending=db.execute("SELECT ref FROM intents WHERE kind='entry' AND pair=? AND end_ms=?",
                           (pair,end)).fetchone()
        assert pending==(None,), 'C11_CRASH_RECEIPT_ALREADY_ACKNOWLEDGED'
    print('C11_CRASH_DURABLE_NATIVE_FILL_BEFORE_ACK',flush=True)
    os._exit(97)


def prove_paper_lifecycle(worker, policy, initial_wire, native_callbacks, pair,
                          end, clock, activate_fill):
    """Continue an acquired/committed Worker close through one genuine simulated fill."""
    from freqtrade.enums import CandleType
    from freqtrade.exchange import Exchange
    from freqtrade.persistence import Order, Trade
    from c11_native_rules import PositionFacts
    from freqtrade.freqtradebot import FreqtradeBot
    import freqtrade.freqtradebot as ft_mod

    bot = worker.freqtrade
    restart=os.environ.get('C11_CI_DURABLE_FILL_RESTART','no')
    assert isinstance(bot, FreqtradeBot) and bot.native_paper_exchange()
    assert not Trade.get_trades().all(), 'C11_LIFECYCLE_MUST_START_WITH_EMPTY_PAPER_LEDGER'
    initial_clock=clock[0]
    # Start after acquisition and deliberately inside the fill minute.
    clock[0]=max(initial_clock,end+1_000)
    assert end < clock[0] < end+MINUTE, (
        'C11_LIFECYCLE_NO_ROOM_FOR_DELAYED_FILL',initial_clock-end)
    exchange=bot.exchange
    market=exchange.markets[pair]
    symbol=market['id']
    reference,=policy.bars.range(symbol,MINUTE,end-MINUTE,end,clock[0])
    inputs, price=known_positive_inputs(symbol,end,clock[0],reference.close)
    assert price == reference.close
    tick = .000001
    ask = ceil_tick(price*1.001,tick)
    level_two = ceil_tick(price*1.004,tick)
    assert price < ask < level_two < price*1.01

    # The native quote and risk functions use precision, leverage tiers and
    # ATR facts supplied by the fixture; not an alternate decision or fill.
    filters=[
        dict(filterType='LOT_SIZE',stepSize='0.001',minQty='0.001',maxQty='100000'),
        dict(filterType='MARKET_LOT_SIZE',stepSize='0.001',minQty='0.001',maxQty='100000'),
        dict(filterType='PRICE_FILTER',tickSize=str(tick)),
        dict(filterType='MIN_NOTIONAL',notional='5')]
    tier=Exchange.parse_leverage_tier(None,dict(minNotional=0,maxNotional=1000000,
                                         maintenanceMarginRate=.005,maxLeverage=20,info={'cum':0}))
    assert 'info' not in tier and tier['maintAmt']==0.
    attrs=dict(known=True,observed_at_ms=end,
               loss_atr15=.10,guard_atr5=.10,guard_multiplier=2.,
               signed_er=.2,previous_signed_er=.2,
               source_at15=end,source_at5=end,source_at_er=end)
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
        overrides.enter_context(patch.dict(market['precision'],{'price':tick}))
        overrides.enter_context(patch.dict(exchange._leverage_tiers,{pair:[tier]}))
        overrides.enter_context(patch.object(ft_mod,'datetime',Clock))
        from freqtrade.exchange import exchange as ft_exchange
        from freqtrade.persistence import trade_model
        overrides.enter_context(patch.object(ft_exchange,'dt_now',lambda:Clock.now(timezone.utc)))
        # Native market Dry Run does not return lastTradeTimestamp. Its ORM
        # actually stamps a closed order via the imported dt_ts() fallback,
        # not this module's dt_now alias. Keep the native stamping path.
        original_dt_ts=trade_model.dt_ts
        overrides.enter_context(patch.object(trade_model,'dt_ts',
            lambda *a,**kw: original_dt_ts(*a,**kw) if a or kw else clock[0]))
        overrides.enter_context(patch.object(exchange,'get_funding_fees',return_value=0.))
        overrides.enter_context(patch.object(policy.facts.features,'read',
                                                side_effect=lambda _bot,_pair,close,**_: dict(attrs,E=close)))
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
        market_depth={'timestamp':clock[0]+83, 'symbol':pair,
                      'asks':[[ask,.001],[level_two,100000.]], 'bids':[[price,100000.]]}
        # Missing execution data is failure to obtain a native result, not
        # a C11 strategy veto. Do not fabricate a fill or keep an uncertain
        # reservation where the exact paper executor returned no order.
        with patch.object(Exchange,'fetch_l2_order_book',return_value=None) as missing_book:
            activate_fill[0]=True
            try:
                assert bot.create_trade(pair) is False, 'C11_LIFECYCLE_FILL_FABRICATED_FOR_MISSING_BOOK'
            finally:
                activate_fill[0]=False
            assert missing_book.call_args_list==[((pair,20),{})], (
                'C11_LIFECYCLE_MISSING_BOOK_NOT_REQUESTED_BY_NATIVE_EXECUTOR',missing_book.call_count)
        assert not Trade.get_trades().all()
        assert policy.slots.db.execute('SELECT count(*) FROM intents').fetchone()==(0,), (
            'C11_LIFECYCLE_CONFIRMED_UNSENT_RESERVATION_NOT_RELEASED')

        # Use a real position in the disposable SQLite ledger. Only in the
        # ordinary replay: the separate interruption fixture requires a flat
        # account so the recovered fill is unambiguous.
        incumbent=None
        if restart=='no':
            other='FIXTUREHELD/USDT:USDT'
            origin=end-15*MINUTE
            opened=datetime.fromtimestamp((origin+1_000)/1000,timezone.utc)
            ref='dry_run_buy_FIXTUREHELD_hold_test'
            incumbent=Trade(exchange='binance',pair=other,
                base_currency='FIXTUREHELD',stake_currency='USDT',is_open=True,is_short=False,
                amount=10.,stake_amount=2.,open_rate=1.,fee_open=.0005,
                fee_close=.0005,open_date=opened,stop_loss=.94,initial_stop_loss=.94,
                leverage=5.,funding_fees=0.,enter_tag='c11_primary')
            incumbent.orders.append(Order(ft_order_side='buy',ft_pair=other,
                ft_is_open=False,ft_amount=10.,ft_price=1.,order_id=ref,status='closed',
                symbol=other,side='buy',order_type='market',price=1.,average=1.,
                amount=10.,filled=10.,remaining=0.,cost=10.,order_date=opened,order_filled_date=opened))
            Trade.session.add(incumbent)
            Trade.commit()
            with policy.slots.db:
                policy.slots.db.execute("INSERT INTO intents VALUES ('entry',?,?,?,?)",
                                        (other,origin,10.,ref))
                policy.slots.db.execute('INSERT INTO c11_slot_claim VALUES (?,?,?,?,NULL,NULL,NULL)',
                                        (other,origin,'FIXTUREHELDUSDT',0))
                policy.slots.db.execute('INSERT INTO c11_paper_buy_receipt VALUES (?,?,?,?,?,?,?)',
                                        (other,origin,ref,.999,1.,1.,origin+1_000))
            assert policy.reconcile_restart(bot) and policy.slots.owns(incumbent), (
                'C11_LIFECYCLE_SYNTHETIC_INCUMBENT_IS_NOT_NATIVE_OWNED')
            original_position=policy.facts.position_state
            def position_input(real_bot,trade,decision):
                if trade.id==incumbent.id and trade.pair==other and decision==end:
                    assert policy.facts.campaign_entry(trade)==(origin,10.)
                    # This case supplies incumbent mark/floors at the risk
                    # data boundary; real sizing, ownership and order remain.
                    return PositionFacts(other,10.,1.,1.02,.94,0.,0.,False,0.)
                return original_position(real_bot,trade,decision)
            overrides.enter_context(patch.object(policy.facts,'position_state',side_effect=position_input))

        requested=[]
        before_native_create=[]
        def depth_receipt(request_pair, limit):
            assert request_pair==pair
            requested.append(limit)
            return market_depth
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
                    if restart in ('yes','clean'):
                        # Independently witnessed by the fixture's upstream
                        # native clock before either fill or recovery writes.
                        # It is not read from the receipt under test.
                        proof=Path('/c11-paper/restart-native-fill-clock.json')
                        assert not proof.exists() and end<clock[0]<end+MINUTE
                        proof.write_text(json.dumps((pair,end,clock[0])))
                    if restart=='yes':
                        with patch.object(bot.entry_journal,'acknowledge_paper_buy',
                                          side_effect=SimulatedInterruption):
                            try:
                                bot.create_trade(pair)
                            except SimulatedInterruption:
                                pass
                            else:
                                raise AssertionError('C11_CRASH_DID_NOT_REACH_ACK_BOUNDARY')
                        durable_interruption(policy,pair,end)
                    if restart=='clean':
                        assert bot.create_trade(pair), 'C11_CLEAN_HANDOFF_INITIAL_FILL_FAILED'
                        held,=Trade.get_open_trades()
                        order,=held.orders
                        assert policy.slots.owns(held) and policy.slots.paper_buy_receipt(pair,end,order.order_id)
                        assert not order.ft_is_open
                        proof=[held.id,held.pair,held.amount,held.open_rate,held.initial_stop_loss,order.order_id]
                        Path('/c11-paper/clean-handoff-fixture.json').write_text(json.dumps(proof))
                        print('C11_CLEAN_HANDOFF_OLD_WORKER_DURABLE_POSITION',flush=True)
                        return
                    assert incumbent is not None
                    incumbent_id=incumbent.id
                    from freqtrade.persistence import PairLocks
                    with patch.dict(bot.config,{'max_open_trades':3}), \
                            patch.object(bot,'create_trade',wraps=bot.create_trade) as create_spy, \
                            patch.object(bot.strategy,'get_entry_signal',wraps=bot.strategy.get_entry_signal) as signal_spy, \
                            patch.object(bot,'execute_entry',wraps=bot.execute_entry) as execute_spy, \
                            patch('native_worker.ordered_entry_pairs',return_value=[pair]), \
                            patch.object(bot,'enter_nw5',return_value=0), \
                            patch.object(bot.archived_routes,'supplement',return_value=0):
                        assert Trade.get_open_trade_count()==1
                        slots=bot.get_free_open_trades()
                        assert slots==2, ('C11_LIFECYCLE_AVAILABLE_SLOTS',slots)
                        entered=bot.enter_positions(slots)
                        if entered!=1:
                            print('C11_LIFECYCLE_MANAGED_COUNTS',slots,entered,
                                  int(PairLocks.is_global_lock(side='*')),
                                  create_spy.call_count,signal_spy.call_count,execute_spy.call_count,
                                  len(requested),len(before_native_create),flush=True)
                            raise AssertionError('C11_LIFECYCLE_MANAGED_FILL_DID_NOT_COMPLETE')
                    still_open=[t for t in Trade.get_open_trades() if t.id==incumbent_id]
                    assert len(still_open)==1 and still_open[0].stop_loss==.94
                    assert len([t for t in Trade.get_open_trades() if t.pair==pair])==1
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
        # The one Native Freqtrade call owns execution-price observation.
        # Any extra C11 prefetch here would introduce a new admission veto.
        assert before_native_create==[()] and requested[:1]==[20], (
            'C11_LIFECYCLE_MARKET_PREFETCH_REINTRODUCED', len(before_native_create), len(requested))
        print('C11_LIFECYCLE_DEPTH_COUNTS',0,20,len(requested),flush=True)
        trade,=(t for t in Trade.get_open_trades() if t.pair==pair)
        assert trade.open_rate > ask > price, ('C11_PAPER_MARKET_ORDER_DID_NOT_WALK_LEVELS',trade.open_rate,ask,price)
        assert not bot.create_trade(pair), 'C11_LIFECYCLE_DUPLICATE_NATIVE_BUY'
        campaign=policy.facts.campaign_entry(trade)
        assert campaign is not None, 'C11_LIFECYCLE_FILL_NOT_BOUND_TO_NATIVE_CAMPAIGN'
        stop=trade.initial_stop_loss
        assert stop==ceil_tick(trade.open_rate*.94,tick), (
            'C11_LIFECYCLE_NATIVE_STOP_WRONG_ANCHOR',stop,trade.open_rate,price,tick)
        fill_ms=int(trade.orders[0].order_filled_utc.timestamp()*1000)
        print('C11_LIFECYCLE_CLOCK_OFFSETS',initial_clock-end,clock[0]-end,fill_ms-end,flush=True)
        assert end < fill_ms < end+MINUTE, ('C11_LIFECYCLE_EXPECTED_INTRAMINUTE_FILL',fill_ms-end)
        # This bar touched the stop before the fill; whole-minute OHLC alone
        # cannot timestamp that touch. A complete later bar is benign.
        first_open=end+MINUTE
        clock[0]=first_open+500
        mark=trade.open_rate
        prefill=ClosedBar(end,clock[0],mark,mark*1.001,stop*.99,mark,10_000,mark*10_000)
        policy.bars.record(symbol,MINUTE,(prefill,))
        with patch.object(policy.facts.features,'read',side_effect=AssertionError(
                'C11_LIFECYCLE_USED_AMBIGUOUS_PRE_FILL_EXTREMES')):
            assert policy.facts._early(bot,trade,first_open,campaign) is None
        next_close=first_open+MINUTE
        clock[0]=next_close+500
        policy.bars.record(symbol,MINUTE,(ClosedBar(first_open,clock[0],mark*.9995,
                                    mark*1.001,mark*.999,mark,10_000,mark*10_000),))
        meta=(dict(tick=tick), (tier,))
        with patch.object(policy.facts,'market_meta',return_value=meta):
            try:
                danger=policy.facts._early(bot,trade,next_close,campaign)
            except KeyError as exc:
                # Only known schema field names from this public-data fixture.
                fields={'id','tick','minNotional','maintenanceMarginRate','info','cum',
                        'E','known','loss_atr15','guard_atr5','guard_multiplier','signed_er',
                        'previous_signed_er','source_at15','source_at5','source_at_er'}
                key=exc.args[0] if exc.args and isinstance(exc.args[0],str) and exc.args[0] in fields else 'UNKNOWN'
                print('C11_LIFECYCLE_RISK_FIELD',key,flush=True)
                raise AssertionError('C11_LIFECYCLE_RISK_FIELD_MISSING') from exc
        assert danger is not None, ('C11_LIFECYCLE_NO_EARLY_RISK_RESULT_AT_ACTUAL_FILL_PRICE',
                                    mark,stop,danger,policy.facts.risk_replay_start(trade,campaign[0])-end)
        (state,atr),replayed,_=danger
        assert state.entry==mark and state.hard_stop==stop and state.last_E==next_close
        assert atr.peak==mark*1.001 and tuple(r.open_ms for r in replayed)==(first_open,)
        # The persistent holding reader must use the same first full bar.
        # Probe its real traversal boundary, without claiming mature exits.
        from causal_exit_basis import NativeHoldingEvidence
        reader=NativeHoldingEvidence(None)
        visited=[]
        def observe_first(_bot,_trade,_symbol,holding,row,*_):
            visited.append((holding.old.last_E,holding.atr.last_E,row.open_ms))
            return None
        with patch.object(policy.facts,'market_meta',return_value=meta), \
                patch.object(reader,'_step',side_effect=observe_first):
            assert reader.read(bot,trade,next_close) is None
        assert visited==[(first_open,first_open,first_open)], (
            'C11_LIFECYCLE_PERSISTENT_RISK_INCLUDED_PRE_FILL_BAR',visited)
        event=(trade.id,next_close,state.entry)
        require_local_lifecycle(ledger=Path('/c11-paper/trades.c11.paper.sqlite'),
            pair=pair,symbol=symbol,end=end,actual_wire=initial_wire,
            committed={(symbol,end)},callbacks=native_callbacks,analyzed=analyzed,risk=event)
        assert policy.slots.paper_buy_receipt(pair,end,trade.orders[0].order_id)[:3]==(price,ask,trade.open_rate)
    print('C11_PACKAGED_OCCUPIED_WITH_ROOM_ORIGINAL_ENTRY_PERSISTS_BUY')
    print('C11_PACKAGED_PAPER_FILL_AND_FIRST_RISK_WITH_DIFFERENT_ASK')
