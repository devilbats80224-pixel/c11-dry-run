"""Combined holding-data and native full-exit dispatch regression, offline."""
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from types import SimpleNamespace as N
from unittest.mock import patch

from campaign_journal import CampaignJournal
from causal_bars import CausalBars, ClosedBar, FIVE, HOUR, MINUTE, QUARTER
from causal_exit_basis import EARLY2, Holding, NativeHoldingEvidence
from c11_native_rules import archived_buffered_liquidation
from freqtrade.enums import ExitType
from freqtrade.freqtradebot import FreqtradeBot
from route_worker import ArchivedRoutes

E = 1795894200000
ANCHOR = E - 30 * MINUTE
PAIR, SYMBOL = 'SYNTHETIC/USDT:USDT', 'SYNTHETICUSDT'
ENTRY, HARD, LOT = 100., 94., 10.
CANDLE_OPEN, NATIVE_RATE, NATIVE_AVERAGE = 98., 97.8, 97.7


def fixture(case):
    store = CausalBars(':memory:')
    clock = [E + 10_000]
    leading = ClosedBar(ANCHOR, ANCHOR + MINUTE, 100., 100., 100., 100., 1., 100.)
    close = ClosedBar(E-MINUTE, E+1_000, 98., 98., 98., 98., 1., 98.)
    store.record(SYMBOL, MINUTE, tuple(
        replace(leading,open_ms=i,received_ms=i+MINUTE+1_000)
        for i in range(ANCHOR+MINUTE,E-MINUTE,MINUTE)) + (close,))
    for width,begin,end in ((FIVE,ANCHOR,E), (QUARTER,ANCHOR,E),
                            (HOUR,(E//HOUR-2)*HOUR,E//HOUR*HOUR)):
        store.record(SYMBOL,width,tuple(ClosedBar(i,i+width+1_000,100.,100.,98.,100.,1.,
            200. if case=='quote_expanding' and width==FIVE and i>=E-QUARTER else 100.)
            for i in range(begin,end,width)))
    meta={'tick':.001}
    tiers=({'minNotional':0,'maintAmt':0.,'maintenanceMarginRate':.005},)
    buffer=archived_buffered_liquidation(N(price=ENTRY,meta=meta,tiers=tiers),LOT,LOT*ENTRY/5)
    order=N(order_id='dry_run_buy_existing_for_holding_fixture',ft_order_side='buy')
    trade=N(id=1,pair=PAIR,open_rate=ENTRY,initial_stop_loss=HARD,stop_loss=HARD,
            orders=[order],amount=LOT,is_open=True,is_short=False,has_open_orders=False,exit_reason=None)
    first=ANCHOR+MINUTE
    key=sha256(json.dumps([1,PAIR,order.order_id,ANCHOR,LOT,ENTRY,HARD,buffer,.001,None],
                         allow_nan=False).encode()).hexdigest()
    key=sha256(f'{key}:post-fill:{first}'.encode()).hexdigest()
    prior=Holding.start(ANCHOR,ENTRY,HARD)
    prior=replace(prior,old=replace(prior.old,last_E=E-MINUTE),atr=replace(prior.atr,last_E=E-MINUTE))
    with store.db:
        store.db.execute('CREATE TABLE c11_holding(trade_id INTEGER PRIMARY KEY,binding TEXT NOT NULL,payload TEXT NOT NULL)')
        store.db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(1,key,prior.pack()))
    requests=[]
    def query(_bot,sym,width,start,end,limit,**opts):
        request=(sym,width,start,end,limit,opts)
        assert request == (SYMBOL,MINUTE,ANCHOR,ANCHOR+MINUTE,1,{'contiguous':True})
        requests.append(request)
        if case=='late_receipt':
            clock[0]=E+MINUTE+1_000
        store.record(SYMBOL,MINUTE,(replace(leading,received_ms=clock[0]),))
    features=N(read=lambda *_a,**_kw:dict(
        known=True,observed_at_ms=E+1_000,loss_atr15=.10,guard_atr5=.10,
        guard_multiplier=2.,signed_er=.20,previous_signed_er=.20,
        source_at15=E,source_at5=E,source_at_er=E))
    facts=N(features=features,campaign_entry=lambda _:(ANCHOR,LOT),
            risk_replay_start=lambda *_:first,market_meta=lambda *_:(meta,tiers),
            _paper_fill_uses_executable_quote=lambda *_:True)
    journal=CampaignJournal(':memory:')
    journal.owns=lambda _:True
    journal.confirmed_holding=lambda *_:True
    journal.supplement_episode=lambda _:None
    rates=[]
    def rate(pair,side,is_short,refresh):
        assert (pair,side,is_short,refresh)==(PAIR,'exit',False,True)
        rates.append(NATIVE_RATE)
        return NATIVE_RATE
    def venue_open(query):
        assert query==dict(symbol=SYMBOL,interval='1m',startTime=E,endTime=E+MINUTE-1,limit=1)
        return [[E,str(CANDLE_OPEN),0,0,0,0,E+MINUTE-1,0,1]]
    def no_extra_book(_):
        raise AssertionError('C11_INTEGRATION_CALLED_EXTRA_BOOK_VETO')
    bot=N(config={'dry_run':True},native_paper_exchange=lambda:True,
          exchange=N(get_rate=rate,markets={PAIR:{'id':SYMBOL}},
                     _api=N(fapiPublicGetKlines=venue_open,fapiPublicGetTickerBookTicker=no_extra_book)),
          policy=N(bars=store,candles=N(query=query),facts=facts),entry_journal=journal,
          campaign=lambda t:f'{t.id}:{t.pair}',hard_guard=N(trim_can_resume=lambda _:True))
    holding=NativeHoldingEvidence(lambda *_a,**_kw:'NOT_SCHEDULED')
    routes=ArchivedRoutes(N(exit=holding.read))
    native_calls=[]
    def native_market_dispatch(current,position,price,decision):
        assert current is bot and position is trade
        assert (price,decision.exit_type,decision.exit_reason)==(NATIVE_RATE,ExitType.CUSTOM_EXIT,EARLY2)
        native_calls.append((price,decision.exit_reason))
        when=datetime.fromtimestamp(clock[0]/1000,timezone.utc)
        position.orders.append(N(order_id='dry_run_sell_exact_early2_fixture',
            safe_amount=LOT,safe_filled=LOT,ft_order_side='sell',ft_pair=PAIR,
            status='closed',ft_is_open=False,average=NATIVE_AVERAGE,order_date_utc=when,order_filled_utc=when))
        position.exit_reason=decision.exit_reason
        return True
    with patch('time.time_ns',side_effect=lambda:clock[0]*1_000_000), \
         patch.object(FreqtradeBot,'execute_trade_exit',side_effect=native_market_dispatch):
        sent=routes.after_native_protection(bot,trade)
        if case=='late_receipt':
            # The active wall-clock is already at E+1 minute. Re-read the
            # original closed decision, not that new minute's fixture.
            assert holding.read(bot,trade,E) is None, 'C11_COMBINED_STALE_EARLY2_REPLAYED'
        else:
            assert not routes.after_native_protection(bot,trade), 'C11_COMBINED_EARLY2_DUPLICATE_NATIVE_EXIT'
    saved=Holding.restore(store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=1').fetchone()[0])
    expected=case=='on_time'
    assert (sent,len(requests),len(native_calls),len(rates),saved.queue())==(
        expected,1,int(expected),int(expected),EARLY2 if expected else None), (
            'C11_COMBINED_HELD_EARLY2_MARKET_DISPATCH',case,sent,requests,native_calls,rates,saved.queue())
    assert saved.old.last_E==E and saved.old.hard_stop==HARD
    if expected:
        assert journal.settled_route(trade,trade.orders[1:])==(E+MINUTE,EARLY2)
        assert trade.orders[-1].average==NATIVE_AVERAGE!=NATIVE_RATE
    journal.db.close()
    store.db.close()


if __name__=='__main__':
    for case in ('on_time','quote_expanding','late_receipt'):
        fixture(case)
    print('C11_INTEGRATED_EARLY2_ON_TIME_NATIVE_SELL_NO_RETRO_OR_NEGATIVE_FILL')
