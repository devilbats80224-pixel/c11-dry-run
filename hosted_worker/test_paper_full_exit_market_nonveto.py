"""Full C11 exits keep strategy authorization and recognize native slippage."""
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace as N
from unittest.mock import patch

from archived_routes import CONTOURS, MatureState
from campaign_journal import CampaignJournal
from causal_exit_basis import CausalExitBasis, Holding, EARLY2, HOUR_GAP, HOUR_TOUCH
from freqtrade.enums import ExitType
from freqtrade.freqtradebot import FreqtradeBot
from route_worker import ArchivedRoutes

M = 60_000
END = 1795894200000
ENTERED = END - 32*M
PAIR = 'SYNTHETIC/USDT:USDT'
SYMBOL = 'SYNTHETICUSDT'


def test_managed_full_sell_dispatch():
    quarter = END // (15*M) * (15*M)
    highs = tuple((quarter - (29-i)*M, 108. if i < 15 else 105.) for i in range(30))
    core = Holding.start(ENTERED, 100., 90.)
    core = replace(core, old=replace(core.old, last_E=END))
    tightened = replace(core, old=replace(core.old, passed_stage=95.))
    cases = (
        ('queued_spread', replace(core, early2_pending=True), 102., 101., END+20, EARLY2),
        ('gap_venue_clock_leads', tightened, 94., 93.9, END+131, HOUR_GAP),
        ('touch_thin_stale_bid', tightened, 98., 94.4, END+1, HOUR_TOUCH),
        ('contour_slippage', replace(core, mature=MatureState(line=100.)), 102., 99., END+20, CONTOURS[1]),
        ('untouched_original_floor', tightened, 98., 97., END+20, None),
        ('hard_stop_priority', tightened, 94., 89., END+20, None),
    )
    errors = []
    for i, (case, holding, opening, native_rate, quote_clock, reason) in enumerate(cases, 1):
        now = END + (2222 if case == 'touch_thin_stale_bid' else 40)
        reads = []
        api = N(fapiPublicGetKlines=lambda _: [[END,str(opening),0,0,0,0,END+M-1,0,1]],
                fapiPublicGetTickerBookTicker=lambda _: reads.append('book') or
                {'symbol':SYMBOL,'time':quote_clock,'bidPrice':str(native_rate),'bidQty':'0.25'})
        exchange = N(_api=api, markets={PAIR:{'id':SYMBOL}},
                     get_rate=lambda *_a, **_k: reads.append('native') or native_rate)
        trade = N(id=i, pair=PAIR, amount=20., is_open=True, is_short=False, has_open_orders=False,
                  initial_stop_loss=90., stop_loss=90., orders=[], exit_reason=None)
        journal = CampaignJournal(':memory:')
        journal.owns = lambda _: True
        bot = N(native_paper_exchange=lambda:True, exchange=exchange, entry_journal=journal,
                campaign=lambda t:f'{t.id}:{t.pair}', hard_guard=N(trim_can_resume=lambda _:True),
                policy=N(facts=N(campaign_entry=lambda _:(ENTERED,20.))))
        basis = CausalExitBasis(i,PAIR,ENTERED,END,holding,104.,highs)
        routes = ArchivedRoutes(N(exit=lambda *_:basis))
        called = []

        def native_send(_bot, record, rate, check):
            called.append((rate,check.exit_type,check.exit_reason))
            record.exit_reason = check.exit_reason
            record.orders.append(N(order_id=f'dry_run_sell_full_{i}', ft_order_side='sell', ft_pair=PAIR,
                                   status='closed', ft_is_open=False, safe_amount=20., safe_filled=20.,
                                   average=round(rate-.2,4),
                                   order_date_utc=datetime.fromtimestamp(now/1000,timezone.utc),
                                   order_filled_utc=datetime.fromtimestamp(now/1000,timezone.utc)))
            return True

        with patch('time.time_ns', return_value=now*1_000_000), \
             patch.object(FreqtradeBot,'execute_trade_exit',side_effect=native_send):
            sent = routes.after_native_protection(bot,trade)
            repeated = routes.after_native_protection(bot,trade)
        want = (reason is not None)
        if (sent, repeated, called) != (want, False, [(native_rate,ExitType.CUSTOM_EXIT,reason)] if want else []):
            errors.append((case,'native_market_dispatch','expected',reason,'actual',called))
        if want and (reads.count('native') != 1 or 'book' in reads):
            errors.append((case,'repeat_or_extra_market_read',tuple(reads)))
        if want and sent and journal.settled_route(trade,trade.orders) != (END+M,reason):
            errors.append((case,'native_fill_slippage_not_reconciled'))
        journal.db.close()

    # Independently expose both pre-send and post-fill vetoes on the baseline.
    j = CampaignJournal(':memory:')
    ref = 'dry_run_sell_existing_market_fixture'
    assert j.reserve_route_exit(99,PAIR,END,EARLY2,20.,101.)
    j.acknowledge_route_exit(99,ref)
    trade = N(id=99,pair=PAIR,exit_reason=EARLY2)
    order = N(order_id=ref,ft_order_side='sell',ft_pair=PAIR,status='closed',ft_is_open=False,
              average=100.8,safe_filled=20.,order_date_utc=datetime.fromtimestamp((END+40)/1000,timezone.utc),
              order_filled_utc=datetime.fromtimestamp((END+40)/1000,timezone.utc))
    if j.settled_route(trade,[order])!=(END+M,EARLY2):
        errors.append(('native_receipt', 'expected recorded average 100.8 accepted even though reference=101'))
    delayed = N(**{**vars(order), 'order_filled_utc':datetime.fromtimestamp((END+M+40)/1000,timezone.utc)})
    if j.settled_route(trade,[delayed])!=(END+2*M,EARLY2):
        errors.append(('native_delayed_receipt', 'expected release only after actual verified late fill'))
    for change in ({'order_id':'dry_run_sell_different'}, {'safe_filled':19.}, {'average':0.},
                   {'ft_pair':'OTHER/USDT:USDT'}, {'status':'open','ft_is_open':True},
                   {'order_date_utc':delayed.order_filled_utc}):
        assert j.settled_route(trade,[N(**{**vars(order),**change})]) is None
    j.db.close()
    assert not errors, ('C11_FULL_EXIT_MARKET_NONSTRATEGY_VETO',errors)


if __name__ == '__main__':
    test_managed_full_sell_dispatch()
    print('C11_PACKAGED_FULL_EXIT_VETO_REMOVED_AND_NATIVE_SLIPPAGE_RECONCILED')
