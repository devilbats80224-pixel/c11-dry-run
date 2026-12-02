"""A newly closed minute must not turn a proven trail touch into a silent freeze."""
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from types import SimpleNamespace as N
from unittest.mock import patch

from campaign_journal import CampaignJournal
from causal_bars import CausalBars, ClosedBar, MINUTE
from causal_exit_basis import ATR_TOUCH, Holding, NativeHoldingEvidence
from c11_native_rules import archived_buffered_liquidation
from freqtrade.enums import ExitType
from freqtrade.freqtradebot import FreqtradeBot
from route_worker import ArchivedRoutes

E = 1795894260000
PAIR, SYMBOL = 'SYNTHETIC/USDT:USDT', 'SYNTHETICUSDT'
ENTERED = E - 32*MINUTE
HARD, ENTRY, AMOUNT, FLOOR, RATE = 94., 100., 10., 102., 103.


def exercise(case, low):
    store = CausalBars(':memory:')
    now = E+1250 if case in ('fresh','unavailable_quote') else E+MINUTE+1250
    bar = ClosedBar(E-MINUTE,E+1200,104.,104.5,low,103.5,1.,104.)
    store.record(SYMBOL, MINUTE, (bar,ClosedBar(E,E+MINUTE+1200,103.5,104.,103.,103.5,1.,104.)))
    meta={'tick':.001}
    tiers=({'minNotional':0,'maintAmt':0.,'maintenanceMarginRate':.005},)
    bound=archived_buffered_liquidation(N(price=ENTRY,meta=meta,tiers=tiers),AMOUNT,AMOUNT*ENTRY/5)
    order=N(order_id='dry_run_buy_fresh_trail_fixture',ft_order_side='buy')
    trade=N(id=1,pair=PAIR,open_rate=ENTRY,initial_stop_loss=HARD,stop_loss=HARD,
            orders=[order],amount=AMOUNT,is_open=True,is_short=False,has_open_orders=False,exit_reason=None)
    first=ENTERED+MINUTE
    seal=sha256(json.dumps([1,PAIR,order.order_id,ENTERED,AMOUNT,ENTRY,HARD,bound,.001,None],
                          allow_nan=False).encode()).hexdigest()
    seal=sha256(f'{seal}:post-fill:{first}'.encode()).hexdigest()
    prior=Holding.start(ENTERED,ENTRY,HARD)
    loss=replace(prior.atr.guard.loss,author_armed=True,author_stop=FLOOR)
    atr=replace(prior.atr,published=FLOOR,guard=replace(prior.atr.guard,loss=loss),last_E=E-MINUTE)
    prior=replace(prior,old=replace(prior.old,last_E=E-MINUTE),atr=atr)
    with store.db:
        store.db.execute('CREATE TABLE c11_holding(trade_id INTEGER PRIMARY KEY,binding TEXT NOT NULL,payload TEXT NOT NULL)')
        store.db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(1,seal,prior.pack()))
    facts=N(features=N(read=lambda *_a,**_kw:None),campaign_entry=lambda _:(ENTERED,AMOUNT),
            risk_replay_start=lambda *_:first,market_meta=lambda *_:(meta,tiers),
            _paper_fill_uses_executable_quote=lambda *_:True)
    journal=CampaignJournal(':memory:')
    journal.owns=lambda _:True
    journal.confirmed_holding=lambda *_:True
    journal.supplement_episode=lambda _:None
    rate=[None if case=='unavailable_quote' else RATE]
    bot=N(config={'dry_run':True},native_paper_exchange=lambda:True,
          exchange=N(get_rate=lambda *_a,**_kw:rate[0],markets={PAIR:{'id':SYMBOL}},_api=N()),
          policy=N(bars=store,candles=N(query=lambda *_a,**_kw:None),facts=facts),
          entry_journal=journal,campaign=lambda _:PAIR,hard_guard=N(trim_can_resume=lambda _:True))
    evidence=NativeHoldingEvidence(lambda *_a,**_kw:'NOT_SCHEDULED')
    routes=ArchivedRoutes(N(exit=evidence.read))
    called=[]

    def native_sell(_bot,record,price,decision):
        called.append((price,decision.exit_type,decision.exit_reason))
        clock=datetime.fromtimestamp(now/1000,timezone.utc)
        record.exit_reason=decision.exit_reason
        record.orders.append(N(order_id='dry_run_sell_verified_trail_fixture',ft_order_side='sell',
            ft_pair=PAIR,status='closed',ft_is_open=False,average=102.8,safe_amount=AMOUNT,
            safe_filled=AMOUNT,order_date_utc=clock,order_filled_utc=clock))
        return True

    with patch('time.time_ns',return_value=now*1_000_000), \
         patch.object(FreqtradeBot,'execute_trade_exit',side_effect=native_sell):
        sent=routes.after_native_protection(bot,trade)
        if case=='unavailable_quote':
            assert not sent and not called
            rate[0]=RATE
            sent=routes.after_native_protection(bot,trade)
        again=routes.after_native_protection(bot,trade)
    expected=case!='old'
    assert (sent,again,called)==(expected,False,[(RATE,ExitType.CUSTOM_EXIT,ATR_TOUCH)] if expected else []), (
        'C11_PROVED_FRESH_TRAIL_TOUCH_NEVER_REACHED_NATIVE_SELL',case,low,sent,called)
    if expected:
        assert journal.settled_route(trade,trade.orders[1:])==(E+MINUTE,ATR_TOUCH)
        assert trade.orders[-1].average==102.8 != FLOOR


if __name__=='__main__':
    exercise('fresh',FLOOR)
    exercise('fresh',FLOOR-.05)
    exercise('unavailable_quote',FLOOR)
    exercise('old',FLOOR)
    print('C11_FRESH_TRAIL_CONFIRMED_NATIVE_EXIT_ONCE_WITHOUT_OLD_REPLAY')
