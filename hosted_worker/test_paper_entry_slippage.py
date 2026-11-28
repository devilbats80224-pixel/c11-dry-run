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
    ask = {'symbol': SYMBOL, 'time': clock, 'askPrice': '103.125', 'askQty': '55'}
    def quote(_params):
        return ask.copy()
    api = N(fapiPublicGetTickerBookTicker=quote,
            fapiPublicGetKlines=lambda _: [[E,'101',0,0,0,0,E+59_999,0,1]])
    bot = N(native_paper_exchange=lambda:True,
            exchange=N(_api=api, markets={PAIR:{'id':SYMBOL}}))
    evidence = object.__new__(NativeEvidence)
    evidence.policy = N(bars=N(range=lambda *_: [N(close=100.)]))
    evidence.features = N(read=lambda *_: {'observed_at_ms':E+7_500})
    with patch('time.time_ns', return_value=clock*1_000_000):
        reason = [None]
        token = ORDER_FACT.set(reason)
        try:
            slip = evidence.entry_clock(bot,PAIR,E)
        finally:
            ORDER_FACT.reset(token)
        assert type(slip) is EntryClock and slip.observed_open == 103.125 and slip.side_quantity == 55., (
            'C11_VALID_PAPER_ASK_NOT_USED_WHEN_CANDLE_PRICES_DIFFER',reason[0])
        for changes in ({'symbol':'OTHERUSDT'}, {'time':clock-2_001}, {'askQty':'0'},
                        {'time':clock+1}, {'askPrice':'NaN'}, {'askPrice':'0'}):
            with patch.object(api, 'fapiPublicGetTickerBookTicker', return_value={**ask,**changes}):
                assert evidence.entry_clock(bot,PAIR,E) is None, ('C11_BAD_PAPER_QUOTE_ACCEPTED',list(changes))
    print('C11_VALID_PAPER_ASK_DIFFERS_WITHOUT_CANDLE_PRICE_GATE')
    return slip


def test_native_simulator_uses_one_fresh_snapshot(clock):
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
    quote = clock.snapshot
    depth = PaperBuyDepth(PAIR,((quote.price,2.),(quote.price+.25,4.)),quote.received_ms,quote.expires_ms)
    rate = round(quote.price+.125,3)
    assert depth.market_cost(6.) is not None and depth.market_cost(6.001) is None
    with patch('time.time_ns',return_value=quote.received_ms*1_000_000):
        with patch.object(Exchange,'fetch_l2_order_book',side_effect=AssertionError('C11_PAPER_SECOND_BOOK_OR_WIRE')):
            with ex.observed_paper_buy(PAIR,4.,rate,depth) as guard:
                order=ex.create_order(pair=PAIR,ordertype='market',side='buy',amount=4.,rate=rate,leverage=5)
                assert guard['started']
                assert (order['status'], order['average'], order['filled'], order['remaining']) == (
                    'closed',rate,4.,0.), ('C11_NATIVE_SIMULATED_ASK_FILL_MISSING',order['status'])
                try:
                    ex.create_order(pair=PAIR,ordertype='market',side='buy',amount=4.,rate=rate,leverage=5)
                except PaperEntryQuoteRefused:
                    pass
                else:
                    raise AssertionError('C11_PAPER_QUOTE_REUSED')
    with patch('time.time_ns',return_value=quote.expires_ms*1_000_000):
        with ex.observed_paper_buy(PAIR,4.,rate,depth) as guard:
            try:
                ex.create_order(pair=PAIR,ordertype='market',side='buy',amount=4.,rate=rate,leverage=5)
            except PaperEntryQuoteRefused:
                assert not guard['started']
            else:
                raise AssertionError('C11_EXPIRED_PAPER_SNAPSHOT_USED')
    assert len(ex._dry_run_open_orders) == 1
    print('C11_FT_NATIVE_SIMULATED_ORDER_WALKS_VERIFIED_DEPTH')


def test_short_first_book_expands_and_does_not_block_buy(clock):
    ask=clock.snapshot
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


if __name__ == '__main__':
    clock=test_entry_reference_and_ask_may_differ()
    test_short_first_book_expands_and_does_not_block_buy(clock)
    test_native_simulator_uses_one_fresh_snapshot(clock)
