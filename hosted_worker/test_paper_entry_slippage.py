"""Simulated inputs only; positive/negative checks for the exact packaged evidence gate."""
from types import SimpleNamespace as N
from unittest.mock import patch

from entry_verdict_receipt import ORDER_FACT
from runtime_facts import EntryClock, NativeEvidence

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

if __name__ == '__main__':
    test_entry_reference_and_ask_may_differ()
