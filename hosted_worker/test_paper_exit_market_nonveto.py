"""Archived EARLY_TWO5 geometry must not depend on transient public top bid."""
from datetime import datetime, timezone
from types import SimpleNamespace as N
from unittest.mock import patch

from C11NativePaperCandidate import C11NativePaperCandidate
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.enums import ExitCheckTuple, ExitType
from native_worker import PaperBot
from runtime_facts import NativeEvidence

M = 60_000
ENTERED = 1795894200000
END = ENTERED + 10 * M
PAIR = 'SYNTHETIC/USDT:USDT'
SYMBOL = 'SYNTHETICUSDT'
TAG = 'EARLY_TWO5_FAIL_RECOVERY_PARTIAL'


def test_partial_sell_uses_strategy_open_not_public_book():
    trade = N(id=7, pair=PAIR, amount=20., stake_amount=400., open_rate=100.,
              initial_stop_loss=90., stop_loss=90., leverage=5, has_open_orders=False,
              is_short=False, orders=[], open_date_utc=datetime.fromtimestamp(ENTERED / 1000, timezone.utc))
    expected_bid = {'symbol': SYMBOL, 'time': END + 131, 'bidPrice': '94.5', 'bidQty': '0.25'}
    book_reads = []
    api = N(fapiPublicGetKlines=lambda _: [[END, '95', 0, 0, 0, 0, END+M-1, 0, 1]],
            fapiPublicGetTickerBookTicker=lambda _: book_reads.append(True) or expected_bid)
    bot = object.__new__(PaperBot)
    bot.native_paper_exchange = lambda: True
    bot.exchange = N(_api=api, markets={PAIR: {'id': SYMBOL}})
    evidence = object.__new__(NativeEvidence)
    evidence.campaign_entry = lambda _: (ENTERED, 20.)
    state = N(hard_stop=90., passed_stage=0.)
    atr = N(pending=False, guard=N(loss=N(author_armed=False)))
    evidence._early = lambda *_: ((state, atr), (), 89.)
    with patch('time.time_ns', return_value=(END + 40) * 1_000_000):
        clock = evidence.exit_clock(bot, trade)
    assert clock is not None and clock.observed_open == 95., (
        'C11_EARLY_TWO5_STRATEGY_OPEN_VETOED_BY_TRANSIENT_BOOK',
        'expected active candle open 95 despite bid 94.5 and clock 91ms ahead',
        'actual', getattr(clock, 'observed_open', None))
    assert book_reads == []
    with patch('time.time_ns', return_value=(END + 2_222) * 1_000_000):
        assert evidence.exit_clock(bot, trade).observed_open == 95., 'C11_STALE_BOOK_INVALIDATED_STRATEGY_OPEN'
    missing = api.fapiPublicGetKlines
    api.fapiPublicGetKlines = lambda _: []
    with patch('time.time_ns', return_value=(END + 40) * 1_000_000):
        assert evidence.exit_clock(bot, trade) is None, 'C11_FABRICATED_OPEN_ON_MISSING_CANDLE'
    api.fapiPublicGetKlines = lambda _: [[END, '90', 0, 0, 0, 0, END+M-1, 0, 1]]
    with patch('time.time_ns', return_value=(END + 40) * 1_000_000):
        assert evidence.exit_clock(bot, trade) is None, 'C11_STRATEGY_STOP_LOST_PRIORITY_OVER_TRIM'
    api.fapiPublicGetKlines = missing

    rows = tuple((END-9*M+i*M, *((98.,102.,97.,98.) if i<5 else (97.,99.,92.,93.)))
                 for i in range(10))
    facts = N(campaign='7', entered=ENTERED, decided=END, open_end=END+M, observed_open=95.,
              side_quantity=.25, deadline_ms=END+M, buffer=89., lot=1., tick=.5,
              min_qty=1., min_notional=5., senior_clear=True, stress=False, rows=rows)
    strategy = object.__new__(C11NativePaperCandidate)
    strategy.partial_facts = lambda _: facts
    strategy.hard_guard = N(trim_can_resume=lambda _: True)
    strategy.partial_units = lambda _, stake: abs(stake) / 20.
    reserves = []
    strategy.entry_journal = N(reserve=lambda *args: not bool(reserves) and not reserves.append(args))
    bot.strategy = strategy
    bot.policy = N(partial_facts=lambda *_: facts)
    acknowledged = []
    bot.entry_journal = N(owns=lambda _: True, acknowledge=lambda *args: acknowledged.append(args))
    bot.campaign = lambda _: facts.campaign
    bot.hard_guard = strategy.hard_guard
    with patch('time.time_ns', return_value=(END + 40) * 1_000_000):
        answer = strategy.adjust_trade_position(trade, 94.5)
        assert answer == (-200., TAG), ('C11_EARLY_TWO5_STRATEGY_REJECTED_NATIVE_PRICE_DIFFERENCE', answer)
        assert reserves == [('trim', '7', END, 10.)]
        def native_sell(_self, local_trade, price, _exit_check, **kwargs):
            local_trade.orders.append(N(ft_order_tag=kwargs['exit_tag'], safe_amount=kwargs['sub_trade_amt'],
                                        order_id='dry_run_sell_fixture'))
            assert price == 94.5
            return True

        with patch.object(FreqtradeBot, 'execute_trade_exit', autospec=True, side_effect=native_sell) as native:
            result = bot.execute_trade_exit(trade, 94.5, ExitCheckTuple(ExitType.PARTIAL_EXIT),
                                            exit_tag=TAG, sub_trade_amt=9.)
            assert result is False and native.call_count == 0
            result = bot.execute_trade_exit(trade, 94.5, ExitCheckTuple(ExitType.PARTIAL_EXIT),
                                            exit_tag=TAG, sub_trade_amt=10.)
            assert result is True, 'C11_EARLY_TWO5_SUBMISSION_VETOED_BY_THIN_BOOK'
            assert native.call_args.args[2] == 94.5 and native.call_args.kwargs['sub_trade_amt'] == 10.
            assert acknowledged == [('trim', '7', END, 'dry_run_sell_fixture')]
            result = bot.execute_trade_exit(trade, 94.5, ExitCheckTuple(ExitType.PARTIAL_EXIT),
                                            exit_tag=TAG, sub_trade_amt=10.)
            assert result is False and native.call_count == 1
    with patch('time.time_ns', return_value=(END + M) * 1_000_000):
        assert evidence.exit_clock(bot, trade) is None
        assert not bot.execute_trade_exit(trade, 94.5, ExitCheckTuple(ExitType.PARTIAL_EXIT),
                                          exit_tag=TAG, sub_trade_amt=10.)
    state.passed_stage = 91.
    with patch('time.time_ns', return_value=(END + 40) * 1_000_000):
        assert evidence.exit_clock(bot, trade) is None


if __name__ == '__main__':
    test_partial_sell_uses_strategy_open_not_public_book()
    print('C11_PACKAGED_EARLY_TWO5_ONLY_ORIGINAL_STRATEGY_GATES_REACH_NATIVE_SELL')
