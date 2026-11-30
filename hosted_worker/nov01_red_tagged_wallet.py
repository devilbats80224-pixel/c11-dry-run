"""Use owned Q/RSR campaigns, exact closed bars and the actual released AKE tag."""
from datetime import date
from types import SimpleNamespace as N
from unittest.mock import patch
from math import isclose

from causal_bars import ClosedBar,FIVE,HOUR,MINUTE,QUARTER
from closed_minute_basis import project_closed_minutes
from historical_public_inputs import kline_day,oi_day
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore
from test_nov01_q_native_sweep import load as q_archive
from test_nov01_rsr_native_primary import END as START,load as rsr_archive
from test_nov01_red_native_primary import END,SYMBOL,RECENT,derive,rows

DAY=date(2026,11,1)
PAIRS={'QUSDT':'Q/USDT:USDT','RSRUSDT':'RSR/USDT:USDT'}
TAG=('AKEUSDT',1793474100000,1793484960000)


def continue_at_red(bot,store):
    from freqtrade.persistence import Trade

    assert bot.slots.active=={'QUSDT':(1,1793496900000),'RSRUSDT':(2,START)}
    assert bot.slots.slots.tags=={0:TAG}
    trades={trade.pair:trade for trade in Trade.get_open_trades()}
    assert set(trades)==set(PAIRS.values())
    oi=ObserverStore(':memory:')
    obs=N(weak=oi.weak_quantity_pair)
    engine=RuntimeRouteEvidence(obs)
    bot.archived_routes=N(evidence=engine)
    tapes={}
    for symbol,load in (('QUSDT',q_archive),('RSRUSDT',rsr_archive)):
        data={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load('1m',DAY),symbol,'1m',DAY)
              if START<e<=END}
        assert tuple(data)==tuple(range(START+MINUTE,END+MINUTE,MINUTE)), (
            'C11_RED_INCUMBENT_ARCHIVE_GAP',symbol)
        hours={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load('1h',DAY),symbol,'1h',DAY)
               if START<e<=END}
        tapes[symbol]=data,hours
        # Quantity is only used for the original weak route, not USD ranking.
        for t,q in oi_day(*load('metrics',DAY),symbol,DAY,quantity=True):
            if START-7*FIVE<=t<=END-FIVE:
                oi.quantity(symbol,t,t,t,dict(symbol=symbol,timestamp=t,sumOpenInterest=str(q)))
    for E in range(START+MINUTE,END+MINUTE,MINUTE):
        now=E+1000
        for symbol,pair in PAIRS.items():
            data,hours=tapes[symbol]
            store.record(symbol,MINUTE,(data[E],))
            for width in FIVE,QUARTER:
                if E%width==0:
                    assert not store.range(symbol,MINUTE,E,E+MINUTE,now)
                    projected=project_closed_minutes(store,symbol,width,E-width,E,now)
                    assert projected,('C11_RED_INCUMBENT_PROJECTION_GAP',symbol,E,width)
                    if not store.range(symbol,width,E-width,E,now):
                        store.record(symbol,width,projected)
            if E%HOUR==0:
                assert E in hours,('C11_RED_INCUMBENT_HOUR_GAP',symbol,E)
                store.record(symbol,HOUR,(hours[E],))
            if E==START+MINUTE and symbol=='RSRUSDT':
                continue  # native order filled after the 10:00 bar open
            with patch('time.time_ns',return_value=now*1_000_000):
                read=engine.exit(bot,trades[pair],E)
                if read is None:
                    saved=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',
                                            (trades[pair].id,)).fetchone()
                    raise AssertionError(('C11_RED_FIRST_INCUMBENT_GUARD',symbol,E,saved))
                assert read.state.old.last_E==read.state.atr.last_E==E
                if E==END:
                    pos=bot.policy.facts.position_state(bot,trades[pair],END)
                    assert pos is not None, ('C11_RED_INCUMBENT_SIZING_UNAVAILABLE',symbol,read.state)
                    print('C11_RED_NATIVE_EXISTING_RISK',symbol,END,pos.mark,pos.stop(),flush=True)
    ready=derive(store)
    raw=rows('5m',RECENT,lower=END-30*MINUTE)
    store.record(SYMBOL,FIVE,raw)
    prev=sum(r.quote for r in raw[:3]); curr=sum(r.quote for r in raw[3:])
    assert isclose(prev,19913.566,abs_tol=.000001) and isclose(curr,59480.7007,abs_tol=.000001)
    with patch('time.time_ns',return_value=(END-1)*1_000_000):
        assert bot.policy.primary_slot_quote(SYMBOL,END) is None, 'C11_RED_FUTURE_QUOTE_ACCEPTED'
    with patch('time.time_ns',return_value=(END+MINUTE)*1_000_000):
        assert bot.policy.primary_slot_quote(SYMBOL,END) is None, 'C11_RED_EXPIRED_QUOTE_ACCEPTED'
    with patch('time.time_ns',return_value=(END+1000)*1_000_000):
        assert bot.policy.primary_slot_quote('MISSINGUSDT',END) is None
        wrong_symbol='LATERECEIPTUSDT'
        # Exact same numbers, but the final row was not received as-of now.
        late=ClosedBar(raw[-1].open_ms,END+2000,*raw[-1].payload())
        store.record(wrong_symbol,FIVE,(*raw[:-1],late))
        assert bot.policy.primary_slot_quote(wrong_symbol,END) is None
        assert not bot.slots.allow(END,wrong_symbol,len(trades))
        assert bot.slots.slots.audit[-1]['group']=='UNKNOWN_NO_REPLENISH'
        assert bot.slots.slots.tags=={0:TAG}
        allowed=bot.slots.allow(END,SYMBOL,len(trades))
    audit=bot.slots.slots.audit[-1]
    assert allowed and (audit['slot'],audit['group'],audit['origin'])==(0,'TAGGED_QUOTE_EXPANSION',TAG), (
        'C11_RED_NATIVE_TAGGED_QUOTE_BINDING_MISSING',prev,curr,audit)
    assert bot.slots.slots.tags=={0:TAG} and set(bot.slots.active)==set(PAIRS)
    print('C11_RED_NATIVE_AKE_TAG_AND_REAL_QUOTE_ELIGIBLE',END,prev,curr,flush=True)
    oi.db.close()
    from nov01_red_native_fill import enter_red
    enter_red(bot,store,ready)
