"""Simulated inputs only; positive/negative checks for the exact packaged evidence gate."""
from types import SimpleNamespace as N
from unittest.mock import patch

from entry_verdict_receipt import ORDER_FACT
from runtime_facts import EntryClock, NativeEvidence
from c11_paper_exchange import C11PaperExchange, PaperEntryQuoteRefused
from native_protection import PaperBuyDepth, paper_buy_depth_for

E = 1795885200000
PAIR = 'SYNTHETIC/USDT:USDT'
SYMBOL = 'SYNTHETICUSDT'

def test_entry_reference_and_ask_may_differ():
    clock = E + 8_000
    def unexpected(*_a,**_k):
        raise AssertionError('C11_DECISION_EVIDENCE_MUST_NOT_READ_ASK_SIZE')
    api = N(fapiPublicGetTickerBookTicker=unexpected, fapiPublicGetKlines=unexpected)
    bot = N(native_paper_exchange=lambda:True,
            exchange=N(_api=api, markets={PAIR:{'id':SYMBOL}}))
    evidence = object.__new__(NativeEvidence)
    evidence.policy = N(bars=N(range=lambda *_: [N(close=100.)]))
    evidence.features = N(read=lambda *_: {'observed_at_ms':E+7_500})
    with patch('time.time_ns', return_value=clock*1_000_000):
        reason = [None]
        token = ORDER_FACT.set(reason)
        try:
            info = evidence.entry_clock(bot,PAIR,E)
        finally:
            ORDER_FACT.reset(token)
    assert type(info) is EntryClock and info.signal_close == 100., (
        'C11_VALID_SIGNAL_REFERENCE_NOT_AVAILABLE_WITHOUT_BOOK_COMPARE',reason[0])
    print('C11_CANDLE_DECISION_EVIDENCE_INDEPENDENT_OF_QUOTE_AND_LIQUIDITY')
    return N(price=103.125,received_ms=clock,expires_ms=clock+2_000)


def test_native_simulator_uses_one_fresh_snapshot(clock, observed_depth=None):
    # The underlying Freqtrade order creation/matching remains real. Market
    # metadata/fees here are fixture inputs and no public venue call is allowed.
    from freqtrade.exchange import Exchange
    ex = object.__new__(C11PaperExchange)
    ex._config = {'dry_run': True}
    ex._dry_run_open_orders = {}
    ex.exchange_has = lambda _: True
    ex.price_to_precision = lambda _pair,p: round(p,3)
    ex.amount_to_contract_precision = lambda _pair,q: round(q,3)
    ex.amount_to_precision = lambda _pair,q: round(q,3)
    ex._amount_to_contracts = lambda _pair,q: q
    ex._contracts_to_amount = lambda _pair,q: q
    ex.add_dry_order_fee = lambda _pair,order,_mode: {
        **order,'fee': {'cost': order['cost']*.0005,'currency':'USDT','rate':.0005}}
    quote = clock
    depth = observed_depth or PaperBuyDepth(
        PAIR,((quote.price,2.),(quote.price+.25,4.)),quote.received_ms,quote.expires_ms)
    pair = depth.pair
    cost = depth.market_cost(4.)
    assert cost is not None
    rate = round(cost[0],3)
    assert depth.market_cost(6.) is not None and depth.market_cost(6.001) is None
    with patch('time.time_ns',return_value=quote.received_ms*1_000_000):
        with patch.object(Exchange,'fetch_l2_order_book',side_effect=AssertionError('C11_PAPER_SECOND_BOOK_OR_WIRE')):
            with ex.observed_paper_buy(pair,4.,rate,depth) as guard:
                order=ex.create_order(pair=pair,ordertype='market',side='buy',amount=4.,rate=rate,leverage=5)
                assert guard['started']
                assert (order['status'], order['average'], order['filled'], order['remaining']) == (
                    'closed',rate,4.,0.), ('C11_NATIVE_SIMULATED_ASK_FILL_MISSING',order['status'])
                try:
                    ex.create_order(pair=pair,ordertype='market',side='buy',amount=4.,rate=rate,leverage=5)
                except PaperEntryQuoteRefused:
                    pass
                else:
                    raise AssertionError('C11_PAPER_QUOTE_REUSED')
    with patch('time.time_ns',return_value=quote.expires_ms*1_000_000):
        with ex.observed_paper_buy(pair,4.,rate,depth) as guard:
            try:
                ex.create_order(pair=pair,ordertype='market',side='buy',amount=4.,rate=rate,leverage=5)
            except PaperEntryQuoteRefused:
                assert not guard['started']
            else:
                raise AssertionError('C11_EXPIRED_PAPER_SNAPSHOT_USED')
    assert len(ex._dry_run_open_orders) == 1
    print('C11_FT_NATIVE_SIMULATED_ORDER_WALKS_VERIFIED_DEPTH')


def test_short_first_book_expands_and_does_not_block_buy(clock):
    ask=clock
    calls=[]
    def book(pair,limit):
        assert pair==PAIR
        calls.append(limit)
        return {'symbol':PAIR,'timestamp':ask.received_ms,'asks':
                [[ask.price,2.]] if limit==20 else [[ask.price,2.],[ask.price+.25,4.]]}
    with patch('time.time_ns',return_value=ask.received_ms*1_000_000):
        current=paper_buy_depth_for(N(fetch_l2_order_book=book),PAIR,ask.expires_ms,4.)
        assert calls==[20,50] and current is not None and current.market_cost(4.)==(
            ask.price+.125,ask.price+.25), ('C11_SHORT_SHALLOW_BOOK_DID_NOT_EXPAND',calls)
    print('C11_FIRST_DEPTH_SHORT_RETRIES_LARGER_BOOK_AND_WALKS')


def test_depth_failure_exposes_first_stage_without_guessing(clock):
    now, until = clock.received_ms, clock.expires_ms
    examples = (
        ({'symbol': PAIR, 'timestamp': now-2_000, 'asks': [[1., 200.]]},
         until, 'ENTRY_PAPER_DEPTH_STALE'),
        ({'symbol': 'OTHER/USDT:USDT', 'timestamp': now, 'asks': [[1., 200.]]},
         until, 'ENTRY_PAPER_DEPTH_WRONG_PAIR'),
        ({'symbol': PAIR, 'timestamp': now, 'asks': []},
         until, 'ENTRY_PAPER_DEPTH_INVALID_ASKS'),
        ({'symbol': PAIR, 'timestamp': now+1, 'asks': [[1., 200.]]},
         until, 'ENTRY_PAPER_DEPTH_CLOCK_INVALID'),
        ({'symbol': PAIR, 'timestamp': now, 'asks': [[1., 1.]]},
         until, 'ENTRY_PAPER_DEPTH_AVAILABLE_SIZE_SHORT'),
        ({'symbol': PAIR, 'timestamp': now, 'asks': [[1., 200.]]},
         now, 'ENTRY_PAPER_DEPTH_DEADLINE'),
        (None, until, 'ENTRY_PAPER_DEPTH_INVALID_RESPONSE'),
    )
    for payload, deadline, expected in examples:
        first = [None]
        token = ORDER_FACT.set(first)
        try:
            with patch('time.time_ns', return_value=now*1_000_000):
                got = paper_buy_depth_for(N(fetch_l2_order_book=lambda *_: payload), PAIR, deadline, 4.)
        finally:
            ORDER_FACT.reset(token)
        assert got is None and first == [expected], (
            'C11_PAPER_DEPTH_FAILURE_STAGE_HIDDEN', 'expected', expected, 'actual', first[0])
    print('C11_PAPER_DEPTH_DISTINCT_NATIVE_FAILURE_STAGES')


def test_icnt_native_depth_uses_venue_clock_when_mac_is_behind():
    import ccxt
    pair = 'ICNT/USDT:USDT'
    local_received = E + 8_740
    deadline = E + 60_000
    raw = {'lastUpdateId': 123, 'T': local_received + 83,
           'asks': [['0.251', '2'], ['0.253', '4']], 'bids': [['0.250', '10']]}
    checks = (
        (raw['T'] + 18, local_received + 40, deadline, True),
        (raw['T'] - 1, local_received + 40, deadline, False),
        (raw['T'] + 2_100, local_received + 40, deadline, False),
        (raw['T'] + 18, local_received + 40, local_received + 20, False),
    )
    for venue, local_end, until, should_fill in checks:
        clock = iter((local_received-40, local_received, local_end))
        parsed = ccxt.binance().parse_order_book(raw, pair, raw['T'])
        ex = object.__new__(C11PaperExchange)
        ex._api = N(fapiPublicGetTime=lambda: {'serverTime': venue})
        ex.fetch_l2_order_book = lambda *_: parsed
        reason = [None]
        token = ORDER_FACT.set(reason)
        try:
            with patch('native_protection.wall_ms', side_effect=lambda: next(clock)):
                got = paper_buy_depth_for(ex, pair, until, 4.)
        finally:
            ORDER_FACT.reset(token)
        assert (got is not None) == should_fill, (
            'C11_ICNT_VENUE_CLOCK_DEPTH_REJECTED', 'expected_executable', should_fill,
            'actual_executable', got is not None, 'reason', reason[0])
        if got:
            assert got.market_cost(4.) == (.252, .253)
            assert (got.received_ms, got.expires_ms) == (local_end, E + 10_722), (
                'C11_ICNT_VENUE_CLOCK_BOUNDS', 'expected', (local_end, E+10_722),
                'actual', (got.received_ms, got.expires_ms))
            test_native_simulator_uses_one_fresh_snapshot(got, observed_depth=got)
    print('C11_ICNT_CLOCK_SKEW_EXACT_SYMBOL_FRESH_DEPTH_RECOVERED')


def test_native_normalized_ousdt_tiers_reach_paper_order_plan():
    from json import loads
    from pathlib import Path
    from freqtrade.exchange import Exchange
    from c11_native_rules import EntryFacts, archived_buffered_liquidation, paper_entry
    from c11_native_paper_runner import plan_paper_market_buy

    pair='O/USDT:USDT'
    E=1795894200000
    # Deterministic replay of public close/turnover and market precision.
    # The fixed isolated wallet is a CI input, not a user account recording.
    fixture=Path('/freqtrade/freqtrade/exchange/binance_leverage_tiers.json')
    tiers=tuple(Exchange.parse_leverage_tier(None,t) for t in loads(fixture.read_bytes())[pair])
    assert tiers and all('info' not in t and 'maintAmt' in t for t in tiers)
    meta=dict(lot=1.,tick=.0001,minqty=1.,maxqty=200000.,minnotional=5.,maxcost=float('inf'))
    facts=EntryFacts(pair,'OUSDT',E,.9229,1000.,1000.,1443975.0762,46502645.5493,
                     meta,tiers,(),False,False,True)
    slots=N(allow=lambda *_:True)
    try:
        indicative=paper_entry(facts,slots=slots,buffered_liquidation=archived_buffered_liquidation)
    except KeyError as exc:
        if exc.args==('info',):
            raise AssertionError('C11_OUSDT_NATIVE_TIER_REPRESENTATION_REJECTED',
                                 'expected normalized maintAmt', 'consumer required discarded info') from exc
        raise
    assert indicative is not None and indicative.quantity==1719 and indicative.stop==.8676
    at=dict(price=facts.price,meta=meta)
    native=archived_buffered_liquidation(N(**at,tiers=tiers),1719,indicative.stake)
    original=tuple(loads(fixture.read_bytes())[pair])
    assert archived_buffered_liquidation(N(**at,tiers=original),1719,indicative.stake)==native
    for bad, reason in (
        (dict(tiers[0],maintAmt=None),'MAINTENANCE_TIER_UNKNOWN'),
        (dict(tiers[0],info={'cum':1}),'MAINTENANCE_TIER_REPRESENTATION_CONFLICT'),
    ):
        try:
            archived_buffered_liquidation(N(**at,tiers=(bad,*tiers[1:])),1719,indicative.stake)
        except ValueError as exc:
            assert exc.args==(reason,)
        else:
            raise AssertionError('C11_OUSDT_MISSING_OR_CONFLICTING_TIER_ACCEPTED')

    depth=PaperBuyDepth(pair,((.9230,10.),(.9234,10000.)),E+12000,E+14000)
    plan=plan_paper_market_buy(N(price_to_precision=lambda _,v:round(v,4)),pair,facts,slots,
                               archived_buffered_liquidation,depth,indicative.quantity)
    assert plan is not None and 0<plan.quantity<=indicative.quantity and plan.price>.9229
    print('C11_OUSDT_NATIVE_NORMALIZED_TIER_REACHES_PAPER_ORDER_PLAN')


def test_native_allowed_entry_survives_public_quote_loss_and_short_visible_depth():
    from dataclasses import replace
    from json import loads
    from pathlib import Path
    from freqtrade.exchange import Exchange
    from freqtrade.persistence import Trade
    from c11_native_rules import EntryFacts, archived_buffered_liquidation, ceil_tick
    from C11NativePaperCandidate import C11NativePaperCandidate
    from c11_native_paper_runner import C11NativePaperRunner, C11PreAmountOfflineRunnerV1

    pair, symbol, end = 'O/USDT:USDT', 'OUSDT', 1795894200000
    mark = .9229
    source = Path('/freqtrade/freqtrade/exchange/binance_leverage_tiers.json')
    tiers = tuple(Exchange.parse_leverage_tier(None, t) for t in loads(source.read_bytes())[pair])
    meta = dict(lot=1., tick=.0001, minqty=1., maxqty=200000., minnotional=5., maxcost=float('inf'))
    f = EntryFacts(pair, symbol, end, mark, 1000., 1000., 1443975.0762, 46502645.5493,
                   meta, tiers, (), False, False, True)
    volume_cases = {'low_volume': (1., 1.), 'zero_volume': (0., 0.), 'absent_volume': (None, None)}
    allowed = {'short_visible_depth', *volume_cases}
    for case in ('short_visible_depth', *volume_cases, 'no_depth', 'no_strategy_signal',
                 'no_risk_capacity', 'expired_decision'):
        q5, q1h = volume_cases.get(case, (f.q5, f.q1h))
        actual_facts = replace(f, q5=q5, q1h=q1h)
        timeline = end + (61_000 if case == 'expired_decision' else 8_740)
        ex = object.__new__(C11PaperExchange)
        ex._config = {'dry_run': True}
        ex._dry_run_open_orders = {}
        ex.exchange_has = lambda _: True
        ex.price_to_precision = lambda _p, v: round(v, 4)
        ex.amount_to_contract_precision = lambda _p, q: round(q)
        ex.amount_to_precision = lambda _p, q: round(q)
        ex._amount_to_contracts = lambda _p, q: q
        ex._contracts_to_amount = lambda _p, q: q
        ex.add_dry_order_fee = lambda _p, order, _mode: {
            **order, 'fee': {'cost': order['cost']*.0005, 'currency': 'USDT', 'rate': .0005}}
        requests = []
        def quote(_ex, requested, limit):
            requests.append((requested, limit))
            if case in allowed:
                return {'symbol': pair, 'timestamp': timeline+83, 'asks': [[.929, 1.]], 'bids': [[.928, 10.]]}
            return None
        bot = object.__new__(C11NativePaperRunner)
        bot.config = {'dry_run': True, 'stake_currency': 'USDT'}
        bot.exchange = ex
        bot.native_paper_exchange = lambda: True
        bot._entry_open_clock = EntryClock(pair, end, mark, end + 60_000, True)
        bot.entry_inputs = lambda _: (actual_facts, {'scope': N(symbol=symbol, end_ms=end)})
        bot.strategy = N(entry_plan=None, preview_primary=lambda **_: N(
            state='NO_PRIMARY_SIGNAL' if case == 'no_strategy_signal' else 'PRIMARY_SIGNAL_ONLY'))
        bot.buffered_liquidation = archived_buffered_liquidation
        fills = []
        reserve, sent, receipts = [], [], []
        bot.slots = N(allow=lambda *_: case != 'no_risk_capacity', enter=lambda *_: None)
        bot.entry_journal = N(reserve=lambda *_: reserve.append(1) or True,
                              prepare_paper_buy=lambda *args, **kw: receipts.append((args, kw)),
                              acknowledge_paper_buy=lambda *_: None,
                              release_unsent_paper_buy=lambda *_: reserve.pop())

        def native_entry(self, *_a, **_kw):
            plan = self.strategy.entry_plan
            strategy = self.strategy
            confirm = C11NativePaperCandidate.confirm_trade_entry
            assert plan.quantity == 1719 and plan.price == mark
            assert confirm(strategy, pair, plan.quantity, mark, 'c11_primary', 'long')
            assert not confirm(strategy, pair, plan.quantity, mark+.01, 'c11_primary', 'long')
            assert not confirm(strategy, pair, plan.quantity, mark, 'not_authorized', 'long')
            assert not confirm(strategy, pair, plan.quantity, mark, 'c11_primary', 'short')
            stake = C11NativePaperCandidate.custom_stake_amount
            assert stake(strategy, pair, mark, 1000., 0., 5, 'c11_primary', 'long') == plan.stake
            assert stake(strategy, pair, mark, plan.stake/2, 0., 5, 'c11_primary', 'long') == 0.
            sent.append((pair, plan.price))
            order = ex.create_order(pair=pair, ordertype='market', side='buy',
                                    amount=plan.quantity, rate=plan.price, leverage=5)
            assert order['status'] == 'closed' and order['filled'] == plan.quantity and order['remaining'] == 0
            fills.append(N(pair=pair, amount=plan.quantity, stop_loss=ceil_tick(order['average']*.94, meta['tick']),
                           orders=[order], open_rate=order['average']))
            return True

        trace = {'pair':pair,'end':end,'reason':None,'attempted':False}
        from entry_verdict_receipt import ADMISSION
        token = ADMISSION.set(trace)
        try:
            with patch('time.time_ns', return_value=timeline*1_000_000), \
                    patch.object(Trade, 'get_open_trades', side_effect=lambda: list(fills)), \
                    patch.object(Exchange, 'fetch_l2_order_book', quote), \
                    patch.object(C11PreAmountOfflineRunnerV1, 'execute_entry', native_entry):
                result = bot.execute_entry(pair, 10., enter_tag='c11_primary')
        finally:
            ADMISSION.reset(token)
        expected = case in allowed
        expected_sent = expected or case == 'no_depth'
        assert (result, len(fills), len(reserve), len(sent), len(requests)) == (
            expected, int(expected), int(expected), int(expected_sent), int(expected_sent)), (
            'C11_NATIVE_DRY_RUN_RECEIVE_ONLY_ORDER_VETO', 'case', case,
            'expected', (expected, int(expected_sent)), 'actual', (result, len(sent)))
        if expected:
            assert sent == [(pair, mark)] and requests == [(pair,20)]
            assert len(receipts) == 1 and receipts[0][0][4]['average'] == .929
            assert fills[0].open_rate == .929
    print('C11_NATIVE_DRY_RUN_ALLOWED_ENTRY_NO_BOOK_RECEPTION_VETO')


if __name__ == '__main__':
    clock=test_entry_reference_and_ask_may_differ()
    test_depth_failure_exposes_first_stage_without_guessing(clock)
    test_short_first_book_expands_and_does_not_block_buy(clock)
    test_icnt_native_depth_uses_venue_clock_when_mac_is_behind()
    test_native_simulator_uses_one_fresh_snapshot(clock)
    test_native_normalized_ousdt_tiers_reach_paper_order_plan()
    test_native_allowed_entry_survives_public_quote_loss_and_short_visible_depth()
