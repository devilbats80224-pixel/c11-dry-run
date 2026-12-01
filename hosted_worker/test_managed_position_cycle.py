"""Installed C11/Freqtrade process, real isolated ORM positions and exact capacity."""
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace as N
from unittest.mock import patch

from freqtrade.enums import State
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.persistence import Trade, init_db
from native_worker import PaperBot
from owner_wrapper import OwnedWrapper
from unified_owner import UnifiedScheduler
from threading import get_ident

E = 1795934700000
PAIR = 'OTHER/USDT:USDT'
ORDER_PATH = 'original_entry_phase'


def exercise(count, *, expected_slots, pair=PAIR, boundary=E, now=None, actual_advice=None):
    init_db('sqlite://')
    try:
        for i in range(count):
            Trade.session.add(Trade(exchange='binance',pair=f'HELD{i}/USDT:USDT',
                base_currency=f'HELD{i}',stake_currency='USDT',is_open=True,
                amount=10.0,stake_amount=10.0,open_rate=1.0,fee_open=.0005,
                fee_close=.0005,open_date=datetime.fromtimestamp((boundary-900000)/1000,timezone.utc),
                stop_loss=.94,initial_stop_loss=.94,leverage=5.0))
        Trade.commit()
        assert Trade.get_open_trade_count()==count

        events=[]
        bot=PaperBot.__new__(PaperBot)
        bot.config=dict(dry_run=True,max_open_trades=3)
        bot.state=State.RUNNING
        bot.active_pair_whitelist=[pair]
        bot._exit_lock=nullcontext()
        bot._measure_execution=nullcontext()
        untouched_refresh=lambda *_a,**_kw: {}
        bot.exchange=N(reload_markets=lambda:None,refresh_latest_ohlcv=untouched_refresh,markets={},_klines={})
        bot.feed=N(owner_cycle_stamp=lambda:1,warmup_observation_since=lambda _:())
        bot.pairlists=N(create_pair_list=lambda r:r)
        bot.dataprovider=N(refresh=lambda *_:events.append('data_refresh'),_msg_queue=[])
        bot.rpc=N(process_msg_queue=lambda _:None)
        bot._schedule=N(run_pending=lambda:None)
        bot.feature_warmup=N(after_protection=lambda *_a,**_kw:events.append('background_warmup'))
        bot.policy=N(reconcile_restart=lambda _:True)
        def advise(sym):
            events.append(('original_advice',sym))
            if actual_advice is not None:
                assert bot._owned_revisit_protection_completed is True
                actual_advice(sym)
        bot.strategy=N(gather_informative_pairs=lambda:[],bot_loop_start=lambda **_:None,
                       analyze=lambda _:events.append('original_analyze'),
                       analyze_pair=advise,
                       order_types={'stoploss_on_exchange':False},position_adjustment_enable=False)
        bot.native_paper_exchange=lambda:True
        bot.observed_ranked=lambda row:row is current
        bot._refresh_active_whitelist=lambda trades:[pair]
        bot._owned_exit_projection=lambda:None
        bot.update_trades_without_assigned_fees=lambda:None
        bot.manage_open_orders=lambda:events.append('check_orders')
        bot.check_liquidation_warnings=lambda:None
        bot.handle_trade=lambda trade:events.append(('native_protection',trade.id)) or False
        bot.observe_native_positions=lambda:events.append('position_observed')
        bot.enter_nw5=lambda _pairs,_slots:0
        bot.archived_routes=N(supplement=lambda *_:0)

        current=N(pair=pair)
        clock=[boundary+10000 if now is None else now]
        scheduler=N(_owner=lambda:None,worker=N(freqtrade=bot),
                    plan=N(entries=lambda:(boundary,(current,))),wall=lambda:clock[0],
                    commit_and_decide=N(remaining=lambda:1000),
                    adapter=N(ready=N(latency_budget=100)),
                    has_visible_warm_minute=lambda p,end:(p,end)==(pair,boundary),
                    warm=N(claimed=set(),readiness_at=lambda *_:None),
                    offer_after_protection=lambda _:events.append('native_offer'))
        scheduler.advise_managed_after_protection=lambda b:UnifiedScheduler.advise_managed_after_protection(scheduler,b)
        wrapper=N(owner=get_ident(),yielded=True,bot=bot,scheduler=scheduler,
                  fence=N(release_after_observation=lambda:events.append('release_protection')))
        bot._c11_owned_data_lane=N(before_protection=lambda:events.append('begin_protection'),
                                  after_protection=lambda:OwnedWrapper.after_protection(wrapper))

        # The native PaperBot and upstream Freqtrade process, position query,
        # protection loop and slot count remain unpatched. The fixture only
        # provides the surrounding service/market inputs and spies at the exits.
        with patch('native_worker.ordered_entry_pairs',return_value=[pair]), \
             patch.object(FreqtradeBot,'enter_positions',
                 lambda _bot,slots:events.append((ORDER_PATH,slots)) or 0):
            assert bot.get_free_open_trades()==expected_slots
            bot.process()
        assert bot.exchange.refresh_latest_ohlcv is untouched_refresh
        protected=[v for v in events if isinstance(v,tuple) and v[0]=='native_protection']
        advice=('original_advice',pair)
        assert len(protected)==count, ('C11_OPEN_POSITIONS_DID_NOT_REACH_NATIVE_PROTECTION',events)
        assert events.count(advice)==1 and events.count('native_offer')==1, (
            'C11_MANAGED_ACCOUNT_SKIPPED_CURRENT_ADVICE',events)
        assert all(events.index(x)<events.index(advice) for x in protected)
        assert events.index('position_observed')<events.index(advice)
        trades=Trade.get_open_trades()
        assert len(trades)==count and all(t.stop_loss==.94 for t in trades)
        assert [v for v in events if isinstance(v,tuple) and v[0]==ORDER_PATH]==(
            [(ORDER_PATH,expected_slots)] if expected_slots else []), (
            'C11_MANAGED_NATIVE_CAPACITY_WRONG',events)
        if expected_slots:
            assert events.index(advice)<events.index((ORDER_PATH,expected_slots)), (
                'C11_MANAGED_POSITIVE_ADVICE_AFTER_NATIVE_ENTRY_PHASE',
                'expected current eligible verdict before existing entry phase with available capacity',
                events)
        assert bot._owned_revisit_protection_completed is False
    finally:
        Trade.session.remove()


if __name__ == '__main__':
    exercise(1,expected_slots=2)
    exercise(3,expected_slots=0)
    print('C11_NATIVE_OPEN_FULL_PROCESS_PROTECTS_POSITIONS_AND_VISITS_ELIGIBLE_ADVICE')
