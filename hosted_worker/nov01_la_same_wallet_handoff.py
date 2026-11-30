"""Accept only real post-POWR native settlement before the LA historical buy.

The integrated runner supplies the archive loader and the native Freqtrade
funding refresh for RED. This helper does not create precursor positions,
change trade funding, or alter the active deployment.
"""
from datetime import date
from decimal import Decimal
from hashlib import sha256
from math import isclose
import json
from types import SimpleNamespace as N
from unittest.mock import patch

from causal_bars import ClosedBar,FIVE,HOUR,MINUTE,QUARTER
from closed_minute_basis import project_closed_minutes
from historical_public_inputs import kline_day,oi_day
from live_signal_evidence import RuntimeRouteEvidence
from nov01_la_native_order import enter_la
from observer_store import ObserverStore
from test_nov01_la_native_primary import END,derive

DAY=date(2026,11,1)
RED='REDUSDT'
PAIR='RED/USDT:USDT'
ENTERED=1793502900000
POWR_EXIT_CLOSE=1793525520000
FUNDING_SHA='485459f39986234e8b58a3c139f931d73b8bf0bcc4508c2d2b39a6d87532f164'
FUNDING_TIMES=(1793505600001,1793520000003,1793534400003)


def reference_red_funding(blob,now):
    assert sha256(blob).hexdigest()==FUNDING_SHA, 'C11_LA_RED_FUNDING_PROVENANCE_MISMATCH'
    roots=json.loads(blob,parse_float=Decimal)
    rows=tuple((x['fundingTime'],x['fundingRate'],x['markPrice']) for x in roots
               if ENTERED<x['fundingTime']<=min(now,END))
    assert tuple(x[0] for x in rows)==tuple(t for t in FUNDING_TIMES if t<=now), (
        'C11_LA_RED_FUNDING_CLOCK_GAP',tuple(x[0] for x in rows))
    qty=Decimal(1808)
    return -sum((qty*mark*rate for _,rate,mark in rows),Decimal(0))


def continue_into_la(bot,store,*,load_red,funding_receipt,refresh_funding):
    from freqtrade.persistence import Order,Trade

    bot.wallets.update()
    money=(bot.wallets.get_total_stake_amount(),bot.wallets.get_available_stake_amount())
    assert all(isclose(n,w,abs_tol=.000001) for n,w in zip(money,(966.89705549,916.92393549))), (
        'C11_LA_REAL_POST_POWR_WALLET_MISMATCH',money)
    powr=[t for t in Trade.get_trades().all() if t.pair=='POWR/USDT:USDT']
    assert len(powr)==1 and not powr[0].is_open and isclose(powr[0].close_profit_abs,64.1523479,abs_tol=1e-8)
    assert bot.entry_journal.settled_route(powr[0],powr[0].orders)==(POWR_EXIT_CLOSE,'ORIGINAL_ARMED_TRAIL_INTRABAR')
    (red,)=Trade.get_open_trades()
    assert (red.pair,red.amount,red.open_rate,red.initial_stop_loss)==(PAIR,1808.,.1382,.13)
    assert bot.entry_journal.owns(red) and bot.policy.facts.campaign_entry(red)==(ENTERED,1808.)
    assert bot.slots.active=={RED:(0,ENTERED)} and not bot.slots.slots.tags
    assert Order.session.query(Order).count()==9
    head=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(red.id,)).fetchone()
    if head is None:
        start=bot.policy.facts.risk_replay_start(red,ENTERED)
    else:
        from causal_exit_basis import Holding
        restored=Holding.restore(head[0])
        assert not restored.blocked and restored.old.last_E==restored.atr.last_E
        start=restored.old.last_E
    assert ENTERED+MINUTE<=start<END
    tape={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load_red('1m',DAY),RED,'1m',DAY)
          if ENTERED<e<=END}
    hours={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load_red('1h',DAY),RED,'1h',DAY)
           if ENTERED<e<=END}
    assert list(tape)==list(range(ENTERED+MINUTE,END+MINUTE,MINUTE))
    observer=ObserverStore(':memory:')
    route=RuntimeRouteEvidence(N(weak=observer.weak_quantity_pair))
    bot.archived_routes=N(evidence=route)
    try:
        for t,q in oi_day(*load_red('metrics',DAY),RED,DAY,quantity=True):
            if ENTERED<=t<=END-FIVE:
                observer.quantity(RED,t,t,t,dict(symbol=RED,timestamp=t,sumOpenInterest=str(q)))
        for E in range(ENTERED+MINUTE,END+MINUTE,MINUTE):
            now=E+1000
            if not store.range(RED,MINUTE,E-MINUTE,E,now):
                store.record(RED,MINUTE,(tape[E],))
            for width in (FIVE,QUARTER):
                if E%width==0 and not store.range(RED,width,E-width,E,now):
                    out=project_closed_minutes(store,RED,width,E-width,E,now)
                    assert out,('C11_LA_RED_PRIOR_PROJECTION_GAP',E,width)
                    store.record(RED,width,out)
            if E%HOUR==0 and not store.range(RED,HOUR,E-HOUR,E,now):
                assert E in hours,('C11_LA_RED_HOUR_GAP',E)
                store.record(RED,HOUR,(hours[E],))
            if E<=start:
                continue
            with patch('time.time_ns',return_value=now*1_000_000):
                result=route.exit(bot,red,E)
            if result is None:
                state=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(red.id,)).fetchone()
                raise AssertionError(('C11_LA_RED_FIRST_NATIVE_HOLDING_GUARD',E,state))
            assert result.state.old.last_E==result.state.atr.last_E==E
        assert result.active==END and not result.state.queue()
        now=END+1000
        with patch('time.time_ns',return_value=now*1_000_000):
            refresh_funding(bot,red,now)
            fact=bot.policy.facts.position_state(bot,red,END)
        want=reference_red_funding(funding_receipt,END)
        assert fact is not None and isclose(fact.funding,float(want),abs_tol=1e-8), (
            'C11_LA_RED_ACTUAL_FUNDING_UNAVAILABLE',getattr(fact,'funding',None),str(want))
        print('C11_LA_ACTUAL_POST_POWR_WALLET_AND_RED_PROTECTION_READY',END,money,fact.mark,fact.stop(),fact.funding,
              flush=True)
        enter_la(bot,store,derive(store),isolated=False)
    finally:
        observer.db.close()
