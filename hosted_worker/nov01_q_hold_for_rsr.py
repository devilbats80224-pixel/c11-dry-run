"""Advance the actual native Q trade to the RSR primary decision clock."""
from datetime import date
from types import SimpleNamespace as N
from unittest.mock import patch
import json
import math

from causal_bars import ClosedBar, MINUTE, FIVE, HOUR, QUARTER
from closed_minute_basis import project_closed_minutes
from historical_public_inputs import kline_day
from live_signal_evidence import RuntimeRouteEvidence, owned_priority
from runtime_facts import NativeEvidence
from standalone_policy import market_meta
from test_nov01_q_native_sweep import EXPECTED, PAIR, SYM, LISTING, load

END = 1793498400000
DAY = date(2026, 11, 1)


def continue_q(bot, store, trade):
    raw = {close:ClosedBar(t,close,*map(float,values))
           for t,close,*values in kline_day(*load('1m',DAY),SYM,'1m',DAY)
           if EXPECTED < close <= END}
    assert sorted(raw)==list(range(EXPECTED+MINUTE,END+MINUTE,MINUTE)), (
        'C11_Q_HOLDING_OFFICIAL_MINUTE_GAP', sorted(raw))
    hours = tuple(ClosedBar(t,e,*map(float,values))
                  for t,e,*values in kline_day(*load('1h',DAY),SYM,'1h',DAY)
                  if EXPECTED<e<=END)
    facts=bot.policy.facts=NativeEvidence(bot.policy,market_meta)
    engine=RuntimeRouteEvidence(None)
    bot.archived_routes=N(evidence=engine)
    owned=owned_priority(bot,trade)
    assert owned=='NATIVE_HARD_CHECK_ONLY', ('C11_Q_HOLDING_NATIVE_PRIORITY',owned)
    first=facts.risk_replay_start(trade,EXPECTED)
    assert first==EXPECTED+MINUTE, ('C11_Q_HOLDING_RISK_START_CLOCK',first)
    assert facts.campaign_entry(trade)==(EXPECTED,48968.), 'C11_Q_HOLDING_CAMPAIGN_MISSING'
    assert hours and hours[-1].received_ms==END
    result=None
    for E in sorted(raw):
        now=E+1000
        store.record(SYM,MINUTE,(raw[E],))
        for width in (FIVE,QUARTER):
            if E%width==0:
                projected=project_closed_minutes(store,SYM,width,E-width,E,now)
                assert len(projected)==1, ('C11_Q_HOLDING_PROJECT_INPUT_GAP', E,width)
                if not store.range(SYM,width,E-width,E,now):
                    store.record(SYM,width,projected)
        if E%HOUR==0:
            store.record(SYM,HOUR,tuple(h for h in hours if h.received_ms==E))
        if E<=first:
            continue
        with patch('time.time_ns',return_value=now*1_000_000):
            warm=facts.features.read_original_clock(bot,PAIR,E,now)
            assert warm is not None, ('C11_Q_HOLDING_ATR_ER_UNAVAILABLE',E, [
                facts.features.checkpoint.cursor(SYM,w,store.contract_segment(SYM,LISTING,now)) for w in (FIVE,QUARTER)])
            result=engine.exit(bot,trade,E)
            if result is None:
                row=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()
                raise AssertionError(('C11_Q_HOLDING_FIRST_NATIVE_GUARD',E,
                    json.loads(row[0]) if row else 'NO_HOLDING_CHECKPOINT'))
            assert result.state.old.last_E==result.state.atr.last_E==E
            if E==END:
                pos=facts.position_state(bot,trade,E)
                assert pos is not None, ('C11_Q_HOLDING_NOT_ELIGIBLE_FOR_RSR_SIZING',
                     result.state.blocked,result.state.queue(), result.state.old.pending,result.state.atr.pending)
    assert result is not None and result.active==END and math.isfinite(result.previous_close)
    assert trade.is_open and trade.amount==48968. and len(trade.orders)==1
    print('C11_Q_NATIVE_HOLDING_ELIGIBLE_FOR_RSR_SIZING',END,first,
          result.previous_close,result.state.floor(),flush=True)
