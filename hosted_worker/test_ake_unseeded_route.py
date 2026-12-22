"""Bounded historical discovery from exchange bytes; no expected order injected."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
import linecache
import sys
from pathlib import Path
from struct import pack
from types import SimpleNamespace as N
from unittest.mock import patch

from ake_native_archive_tape import ROOT, SYMBOL, METRICS, historical_usd_ratio, market_window
from archived_routes import sweep_offer
from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from closed_oi_value import DAY
from historical_public_inputs import kline_day, oi_day
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore

# Exact archived OHLCV day digests (big-endian epoch ms and five float64s).
# Warmup is input only. It never opens positions or consumes order capacity.
WARM = {
    '2026-10-02':'8b1a9c49925d71a66551b17698c3a92c2f2d718a7e1031270dec293b98f0941c',
    '2026-10-03':'35219febd68d9fc3812040b3c88998e3d9e650b842e4995840242b1b998186cb',
    '2026-10-04':'4dde739977f25c3999b2843ac6afcac24e529789934c177443bf886e913db409',
    '2026-10-05':'a8b993e7769da15f9dc708cf1878d515a17894b8e68a5e6a50bb75783230da7c',
    '2026-10-06':'ea31a877ad3fa897b3a07d5eee3d3fa99bc5a4328d857fb23088694914f11dc4',
    '2026-10-07':'e27090445ad614c222f1efde8fc6177dd64ee3f128efcedcb7473f488f618a7d',
    '2026-10-08':'ad96ae657758a8e055055d1edfda727aa409307e9eccc3525ee3bbd166ed4cf2',
    '2026-10-09':'5ae03ec64ce24a5220012c5f634bee9783c280f4d26b62c1829bdbb2a525f01f',
    '2026-10-10':'f96b1fd1284da04a66ca05310b91713f021fc6758ce6f626ef877a92de0e2e69',
    '2026-10-11':'ee860db72bfbe0dc13d3955aafe6e9d931950c47716efa7374cdd2f020354f1a',
    '2026-10-12':'43955e7b69772cbaa67b2db2dec2d9d1ac5466ebfffa4b5f23016ea103915ad9',
    '2026-10-13':'3268b2bb9e32597c035d9e226701acd591b7d66c09dc471c3c7eee27fbc3a08a',
    '2026-10-14':'2b93602dff50de45a4f92daf3db9036f1e1e4077a4121ecbbc04f6504a973e63',
    '2026-10-15':'babc6c033180f0ffb6468a36733b782b41ffd64b059e8da805bab65f33122008',
    '2026-10-16':'820e683650b3556b26a074b51d7d0818a5f509080386b82dac2a870ec19e0a61',
    '2026-10-17':'5f484c245a25a35f622d294450732867afcf104c8a5cc4858a03e8769947c398',
    '2026-10-18':'56685a2849f9ab177fd21fbdd0975a7c06e74c45d3c4124f68f4a71c654a35ff',
    '2026-10-19':'cf8a78900712da91a5e28f5639e69a50eae8696286ec9ff2e29f3c7769f973a3',
    '2026-10-20':'3ae9f68cd70cc0fbed0f3943670e749553a6439590e14b165fe73e577d9a24d5',
    '2026-10-21':'a866e77e4f9385133c6a0a2cbf35ebeaff1069a44f38740dd05a1763a10f799d',
    '2026-10-22':'e7ad6648485608cd6ae5e3a438657b35ee3b3f6a107f00b5b62356c299d081c5',
    '2026-10-23':'e439b4a257c1531230c146a5d541a35791746e7f3e4fd839ef9cc4dd6234bf93',
    '2026-10-24':'83894b4e1d0c000f7ff267124377e9105624095ec93b61ded5d4aedec7298e61',
    '2026-10-25':'58857ebcb0114e87a4525ccb1a852b020405446c3d5f9d71a5690d0fec6b9b18',
    '2026-10-26':'ef8f904af81de39fcc773c540bdba593daa10564d1a6a7470f70fc7ba948851c',
    '2026-10-27':'b333696d08be381ffcdce2040b736f0d34e515f75e9e6b41e3da06261a858aee',
    '2026-10-28':'a65fb6b3073009458463608f4ffc271a3bc83f857274f844cd1b65a2c53dff7b',
    '2026-10-29':'816da53675dacbc6bf76c3fb204fd751090af19f5e45293fd2f566985e8de1d9',
    '2026-10-30':'c7d8a07f9cd3caa9682e6445c14cd92ec67832bb8df52caceb48ca6a24cac7e6',
    '2026-10-31':'7616c29a9353646ce3748da48c01b65b3c7619f88a3a327993bf3c4826f25eff',
}
# Binance exchangeInfo archive b2be0b98752dce9688beec43740327afda89a03417bcda19f3ce9087c9b2624b.
LISTING = 1758889800000
TAIPEI_FIRST_NOV = 1793462400000
CROSS = 1793472900000
BOUNDARY = 1793473200000
EXPECTED = 1793474100000
PAIR = 'AKE/USDT:USDT'


def market_minutes():
    bars = []
    for key, expected in WARM.items():
        p = ROOT / f'{SYMBOL}-1m-{key}.zip'
        blob = p.read_bytes()
        rows = list(kline_day(blob,sha256(blob).hexdigest(),SYMBOL,'1m',date.fromisoformat(key)))
        check = sha256()
        for opened, closed, *values in rows:
            record = tuple(map(float,values))
            check.update(pack('>q5d',opened,*record[:5]))
            bars.append(ClosedBar(opened,closed,*record))
        assert len(rows)==1440 and check.hexdigest()==expected, (
            'C11_AKE_HISTORICAL_WARM_INPUT_MISMATCH',key,len(rows),check.hexdigest())
    assert all(a.open_ms+MINUTE==b.open_ms for a,b in zip(bars,bars[1:])), 'C11_AKE_WARM_GRID_GAP'
    return bars


def explain_sweep(ev, bot, pair, wall):
    """Do not replace the decision: capture the actual branch at its return."""
    route = ev.sweep.__func__.__code__
    output = {}
    def trace(frame,event,value):
        if event=='call':
            return trace if frame.f_code is route else None
        if event=='return' and value is None:
            v=frame.f_locals
            output.update(line=frame.f_lineno, statement=linecache.getline(route.co_filename,frame.f_lineno-1).strip(),
                          onset=v.get('start'), missing_oi=len(v.get('missing',())),
                          minute_bars=len(v.get('r1',())), native_fives=len(v.get('r5',())),
                          quarter_bars=len(v.get('r15',())), alternatives=v.get('alternate'),
                          raw_nw5_in_episode=sum(x in v.get('raw5',()) for x in v.get('eligible',())),
                          nw15_in_episode=sum(x in v.get('long15',()) for x in v.get('eligible',())),
                          pulse_count=len(v.get('found',())))
        return trace
    previous=sys.gettrace()
    sys.settrace(trace)
    try:
        basis=ev.sweep(bot,pair,wall)
    finally:
        sys.settrace(previous)
    return basis,output


def recover_owned_gaps(store, oi, minutes, now, gaps, expected):
    """Real owner plans, authorizes, persists, then stops at covered history."""
    from native_primary_lane import NativePrimaryLane
    from closed_minute_basis import project_closed_minutes
    published = N(symbol=SYMBOL,pair=PAIR,generation=11,boundary=EXPECTED,origin=LISTING)
    exchange = {r.open_ms:r for r in minutes}
    wire=[]
    active=[True]

    class Wire:
        def __init__(self,authorize):
            self.authorize=authorize
            self.job=None

        def offer(self,job):
            assert self.authorize(job), 'C11_AKE_OWNER_OFFER_NOT_AUTHORIZED'
            assert self.job is None
            self.job=job
            wire.append((job.start,job.stop))
            return True

        def tick(self):
            if self.job is None:
                return None
            j,self.job=self.job,None
            reply=[]
            for t in range(j.start,j.stop,MINUTE):
                row=exchange[t]
                assert row.received_ms<=now[0], 'C11_AKE_ARCHIVE_REQUEST_SAW_FUTURE'
                reply.append([t,str(row.op),str(row.high),str(row.low),str(row.close),
                              str(row.volume),t+MINUTE-1,str(row.quote),1,'0','0','0'])
            return j,(now[0]-1,now[0],reply)

        def close(self):
            pass
    runner=N(wall=lambda:now[0],closed=False,
             queue=N(protection_due=lambda:False,inflight={}))
    test_bot=N(config={'dry_run':True},position_observer=N(store=oi))
    owner=N(store=store,run=runner,worker=N(freqtrade=test_bot),
            tap=N(current=lambda f:f is published and active[0]),
            minute_admission=N(cycle_headroom=lambda:True))
    lane=NativePrimaryLane(owner,Wire)
    try:
        assert all(not project_closed_minutes(store,SYMBOL,QUARTER,g,g+QUARTER,now[0]) for g in gaps)
        for _ in range(3):
            lane.tick_sweep_history((published,),lambda:True)
            lane.pending.drain(lane.complete)
        assert wire==expected, ('C11_AKE_AUTOFILL_FIRST_DIVERGENCE',
            'expected exactly missing intervals, contiguous minutes share a page',expected,'actual requests',wire)
        assert all(project_closed_minutes(store,SYMBOL,QUARTER,g,g+QUARTER,now[0]) for g in gaps)
        active[0]=False
        lane.tick_sweep_history((published,),lambda:True)
        assert wire==expected
        print('C11_AKE_AUTOMATIC_WARM_GAPS_PERSISTED_AND_STOPPED',
              'minutes_by_request',[(b-a)//MINUTE for a,b in wire],flush=True)
    finally:
        lane.close()


def execute_discovered_buy(store, offer, now):
    """Use the actual engine entry and real paper journals from a zero-trade DB."""
    from datetime import datetime, timezone
    from tempfile import TemporaryDirectory
    from math import isclose
    from ccxt import TICK_SIZE
    from freqtrade.enums import MarginMode, TradingMode
    from freqtrade.exchange import Exchange
    from freqtrade.persistence import init_db, Trade, Order
    from freqtrade.wallets import Wallets
    from campaign_journal import CampaignJournal
    from c11_native_rules import archived_buffered_liquidation
    from c11_paper_exchange import C11PaperExchange
    from C11NativePaperCandidate import C11NativePaperCandidate
    from native_candles import NativeCandles
    from native_worker import PaperBot, config_for
    from runtime_facts import EntryClock
    from standalone_policy import StandalonePolicy

    end=offer.end
    quarter=end//QUARTER*QUARTER
    five=market_window('5m',quarter-9*FIVE,end,now)
    fifteen=market_window('15m',quarter-3*QUARTER,quarter,now)
    hour=end//3_600_000*3_600_000
    hours=market_window('1h',hour-2*3_600_000,hour,now)
    # Independent official widths are the prior tested sizing inputs. Do
    # not inject an order, position, or a synthetic rule decision.
    for width, rows in ((FIVE,five),(QUARTER,fifteen),(3_600_000,hours)):
        existing=store.range(SYMBOL,width,rows[0][0],rows[-1][0]+width,now)
        if not existing:
            store.record(SYMBOL,width,tuple(ClosedBar(t,t+width,*x) for t,*x in rows))
    cfg=config_for(1000., [PAIR])
    # The regular bot loader materializes this optional Freqtrade default.
    # This constructor-free fixture must supply it before using native Wallets.
    cfg['amend_last_stake_amount']=False
    market=dict(id=SYMBOL,symbol=PAIR,active=True,linear=True,swap=True,
        settle='USDT',quote='USDT',base='AKE',contractSize=1.,
        precision={'amount':1.,'price':.000001},limits={'cost':{'max':None}},
        info={'onboardDate':LISTING,'filters':[
           dict(filterType='LOT_SIZE',stepSize='1',minQty='1',maxQty='90000000'),
           dict(filterType='MARKET_LOT_SIZE',stepSize='1',minQty='1',maxQty='40000000'),
           dict(filterType='PRICE_FILTER',tickSize='0.000001'),
           dict(filterType='MIN_NOTIONAL',notional='5')]})
    tiers=[dict(minNotional=a,maxNotional=b,maxLeverage=c,
                maintenanceMarginRate=d,maintAmt=e) for a,b,c,d,e in
        ((0,10000,10,.05,0),(10000,50000,5,.1,500),(50000,100000,4,.125,1750),
         (100000,250000,3,.1667,5920),(250000,2500000,2,.25,26745),
         (2500000,5000000,1,.5,651745))]
    book_calls=[]
    def orderbook(_ex,pair,limit):
        assert pair==PAIR and limit==20
        book_calls.append((pair,limit))
        # Explicit simulated orderbook fixture, not historical L2 evidence.
        return {'symbol':pair,'timestamp':now,'asks':[[offer.close,1_000_000.]],'bids':[[offer.close-.000001,100.]]}
    def hour_query(p):
        assert (p['symbol'],p['interval'],p['endTime'])==(SYMBOL,'1h',hour-1)
        return [[t,str(o),str(h),str(l),str(c),str(v),t+3_600_000-1,str(q)]
                for t,o,h,l,c,v,q in hours]
    ex=object.__new__(C11PaperExchange)
    ex._config=cfg
    ex._is_demo_trading=cfg["exchange"].get("demo_trading", False)
    ex.trading_mode=TradingMode.FUTURES
    ex.margin_mode=MarginMode.ISOLATED
    ex._exchange_ws=None
    ex._api_async=None
    ex._dry_run_open_orders={}
    ex._markets={PAIR:market}
    ex._leverage_tiers={PAIR:tiers}
    ex._api=N(id='binance',name='Binance',precisionMode=TICK_SIZE,fapiPublicGetKlines=hour_query)
    ex.get_proxy_coin=lambda:'USDT'
    ex.exchange_has=lambda _:True
    ex.get_option=lambda _k,default=None:default
    ex.price_to_precision=lambda _p,v,**_k:round(v,6)
    ex.amount_to_contract_precision=lambda _p,v:round(v)
    ex.amount_to_precision=lambda _p,v:round(v)
    ex._amount_to_contracts=lambda _p,v:v
    ex._contracts_to_amount=lambda _p,v:v
    ex.get_fee=lambda *_a,**_k:.0005
    ex.get_pair_base_currency=lambda _p:'AKE'
    ex.get_pair_quote_currency=lambda _p:'USDT'
    ex.get_max_leverage=lambda *_:10.
    ex.get_min_pair_stake_amount=lambda *_:1.
    ex.get_max_pair_stake_amount=lambda *_:1000.
    ex.get_liquidation_price=lambda *_a,**_k:.0099
    ex.add_dry_order_fee=lambda _p,o,_m:{**o,'fee':dict(cost=o['cost']*.0005,currency='USDT',rate=.0005)}
    candidate=N(symbol=SYMBOL,generation=17,expires_ns=99)
    bot=object.__new__(PaperBot)
    bot.config=cfg
    bot.exchange=ex
    bot.trading_mode=TradingMode.FUTURES
    bot.margin_mode=MarginMode.ISOLATED
    bot.strategy=object.__new__(C11NativePaperCandidate)
    bot.strategy.entry_plan=None
    bot.strategy.config=cfg
    bot.buffered_liquidation=archived_buffered_liquidation
    bot._notify_enter=lambda *_a,**_k:None
    bot._sweep_offer=offer
    bot.feed=N(candidate=lambda pair:candidate if pair==PAIR else None)
    bot.observed_ranked=lambda f:f is candidate
    clock=datetime.fromtimestamp(now/1000,timezone.utc)
    with TemporaryDirectory(prefix='c11-archive-empty-wallet-') as root:
        database=Path(root)/'trades.sqlite'
        init_db('sqlite:///'+str(database))
        bot.policy=StandalonePolicy(Path(root))
        bot.policy.bars.db.close()
        journal=bot.policy.slots
        journal.ready=True
        journal.pending_sweep=offer
        bot.entry_journal=bot.slots=journal
        bot.policy.bars=store
        bot.policy.candles=NativeCandles(store)
        bot.policy.facts=N(entry_clock=lambda *_:EntryClock(PAIR,end,offer.close,end+MINUTE,True))
        bot.wallets=Wallets(cfg,ex)
        assert Trade.get_trades().all()==[] and Order.session.query(Order).count()==0
        assert bot.wallets.get_available_stake_amount()==1000.
        print('C11_AKE_ACTUAL_NATIVE_EMPTY_WALLET_READY',flush=True)
        try:
            if Path('/nov01-public').is_dir():
                from nov01_gwei_warm_peer import before_ake_entry
                before_ake_entry(bot,store,explain_sweep)
            with patch('time.time_ns',return_value=now*1_000_000), \
                 patch('time.monotonic_ns',return_value=1), \
                 patch('freqtrade.freqtradebot.datetime',wraps=datetime) as ft_clock, \
                 patch('freqtrade.exchange.exchange.dt_now',return_value=clock), \
                 patch('freqtrade.persistence.trade_model.dt_ts',return_value=now), \
                 patch.object(Exchange,'fetch_l2_order_book',orderbook):
                ft_clock.now.return_value=clock
                called=bot.execute_entry(PAIR,bot.wallets.get_trade_stake_amount(PAIR,3),
                                         enter_tag='c11_supplement')
            assert called, 'C11_AKE_REAL_NATIVE_EMPTY_WALLET_ENTRY_BLOCKED'
            opened=Trade.get_open_trades()
            assert len(opened)==1 and len(opened[0].orders)==1
            t=opened[0]; order=t.orders[0]
            seen=journal.paper_buy_receipt(PAIR,end,order.order_id)
            actual=(t.amount,t.stake_amount,t.open_rate,t.stop_loss,t.leverage)
            assert (actual[0],*actual[2:])==(64981.,.01163,.010933,5.) and isclose(actual[1],151.145806), (
                'C11_AKE_REAL_NATIVE_TRADE_DIVERGENCE','expected',(64981.,151.145806,.01163,.010933,5.),'actual',actual)
            assert order.safe_filled==64981 and order.status=='closed' and journal.owns(t) and seen is not None
            assert len(book_calls)==1 and bot.wallets.get_available_stake_amount()<1000
            print('C11_AKE_ACTUAL_NATIVE_EMPTY_WALLET_FILL_PERSISTED',actual,flush=True)
            from test_approved_ake_weak_exit import exercise
            integration = Path('/ake-q-integrated').is_dir()
            trade_id = t.id
            exercise(mode='complete',continued=(bot,t),historical_open_book=integration)
            if integration:
                from nov01_ake_q_wallet import after_ake_exit
                after_ake_exit(bot,store,trade_id)
                from native_wallet_entry_evidence import export_entries, export_closes
                Trade.session.remove()
                entries = export_entries(journal, Trade.get_trades().all())
                held_red = bot._ci_prospective_wallet['red'] is not None
                assert len(entries["events"]) == 5 + held_red, "C11_NATIVE_ENTRY_EXPORT_COUNT"
                with journal.db:
                    journal.db.execute("SAVEPOINT c11_export_negative")
                    journal.db.execute("UPDATE c11_paper_buy_receipt SET fill_price=fill_price*2")
                    try:
                        export_entries(journal, Trade.get_trades().all())
                    except ValueError as exc:
                        assert exc.args[0] == "C11_NATIVE_ENTRY_READBACK_DIVERGENCE", exc
                    else:
                        raise AssertionError("C11_NATIVE_ENTRY_EXPORT_ACCEPTED_CORRUPT_FILL")
                    finally:
                        journal.db.execute("ROLLBACK TO c11_export_negative")
                        journal.db.execute("RELEASE c11_export_negative")
                assert export_entries(journal, Trade.get_trades().all()) == entries
                import json
                print("C11_NATIVE_WALLET_ENTRY_EVIDENCE", json.dumps(entries, sort_keys=True), flush=True)
                exits = export_closes(journal, Trade.get_trades().all())
                assert len(exits["events"]) == 5 and not exits["not_projected"], exits
                assert sum(row["reason"] == "stop_loss" for row in exits["events"]) == 1, exits
                with journal.db:
                    journal.db.execute("SAVEPOINT c11_close_export_negative")
                    journal.db.execute("UPDATE c11_slot_claim SET close_reason='WRONG' WHERE close_ms IS NOT NULL")
                    try:
                        export_closes(journal, Trade.get_trades().all())
                    except ValueError as exc:
                        assert exc.args[0] == "C11_NATIVE_EXIT_SLOT_NOT_RECONCILED", exc
                    else:
                        raise AssertionError("C11_NATIVE_EXIT_EXPORT_ACCEPTED_CORRUPT_CLOSE")
                    finally:
                        journal.db.execute("ROLLBACK TO c11_close_export_negative")
                        journal.db.execute("RELEASE c11_close_export_negative")
                assert export_closes(journal, Trade.get_trades().all()) == exits
                print("C11_NATIVE_WALLET_EXIT_EVIDENCE", json.dumps(exits, sort_keys=True), flush=True)



        finally:
            Trade.session.remove()
            journal.db.close()


def discovery(*, recover=False, contiguous_quarters=1):
    assert TAIPEI_FIRST_NOV < CROSS < BOUNDARY < EXPECTED
    minutes = market_minutes()
    newest, older = EXPECTED-900*QUARTER, EXPECTED-950*QUARTER
    gaps=(newest,older) if recover else ()
    expected=[(g,g+QUARTER) for g in gaps]
    if contiguous_quarters>1:
        # Archive one 45-minute gap or a true gap larger than a single page.
        # Exact expected windows are independent assertions, not the planner.
        gaps=(*gaps,*(newest-i*QUARTER for i in range(1,contiguous_quarters)))
        assert contiguous_quarters in (3,40)
        if contiguous_quarters==3:
            expected=[(newest-2*QUARTER,newest+QUARTER),(older,older+QUARTER)]
        else:
            # 600 missing minutes => 495 + 105, plus independent 15.
            expected=[(newest-32*QUARTER,newest+QUARTER),
                      (newest-39*QUARTER,newest-32*QUARTER),(older,older+QUARTER)]
    raw = {}
    for day,pin in METRICS.items():
        f=ROOT/f'{SYMBOL}-metrics-{day}.zip'
        raw.update(oi_day(f.read_bytes(),pin,SYMBOL,day))
    oi = ObserverStore(':memory:')
    store = CausalBars(':memory:')
    AtrErCheckpoint(store)
    now=[CROSS-1]
    def no_external(*_):
        raise AssertionError('C11_HISTORICAL_DISCOVERY_ATTEMPTED_NETWORK')
    lane = AutoColdAdmission(lambda: now[0],no_external)
    fact=N(symbol=SYMBOL,pair=PAIR,origin=LISTING,boundary=BOUNDARY)
    owner=N(store=store, check_store=lambda:None, tap=N(current=lambda f:f is fact),
            cold_delivery_window=lambda:True,cold_delivery_allows=lambda f:f is fact)
    bot=N(exchange=N(markets={PAIR:dict(id=SYMBOL,info={'onboardDate':LISTING})}),
          position_observer=N(store=oi),policy=N(bars=store))
    # For this one-symbol historical case, rank eligibility is reconstructed
    # from known USD values. The live rank/authorization path is not invoked.
    bot.feed=N(candidate=lambda _p:None)
    bot.observed_ranked=lambda f:f is bot.feed.candidate(PAIR)
    ev=RuntimeRouteEvidence(None)
    try:
        idx=0
        known=set()
        offers=[]
        for e in range(CROSS-FIVE,EXPECTED+FIVE,FIVE):
            now[0]=e+1000
            start=idx
            while idx<len(minutes) and minutes[idx].received_ms<=e:
                idx+=1
            store.record(SYMBOL,MINUTE,tuple(r for r in minutes[start:idx]
                if not any(g<=r.open_ms<g+QUARTER for g in gaps)))
            assert not store.range(SYMBOL,MINUTE,e,e+MINUTE,now[0]), 'C11_AKE_FUTURE_MINUTE_VISIBLE'
            for t in (e-FIVE-DAY,e-FIVE):
                if t not in known:
                    body=json.dumps([{'symbol':SYMBOL,'timestamp':t,'sumOpenInterestValue':str(raw[t])}]).encode()
                    # Separate archive-visible time from real live HTTP receipts.
                    oi.record_usd_oi(SYMBOL,t,t,now[0],now[0],body)
                    known.add(t)
            ratio=historical_usd_ratio(e,now[0])
            assert ratio is not None
            candidate=N(symbol=SYMBOL) if ratio>=Decimal('.20') else None
            bot.feed.candidate=lambda _p,c=candidate:c
            if e==CROSS:
                assert lane.offer_retained(owner,fact)=='AUTO_RETAINED_MINUTES_QUEUED', 'C11_AKE_WARM_NOT_QUEUED'
                lane.tick(owner,prepare_only=True)
                lane.active[2].result(timeout=45)
                lane.tick(owner,ready_only=True)
                assert store.contract_segment(SYMBOL,LISTING,now[0]) is not None, 'C11_AKE_WARM_NOT_INSTALLED'
            if candidate is None:
                assert ev.sweep(bot,PAIR,now[0]) is None, 'C11_AKE_NEGATIVE_OI_OFFERED'
                continue
            # Read copied *closed*, independently pinned native fives where
            # needed for sizing/quote; the 15m primary continues from minutes.
            fives=market_window('5m',e-6*FIVE,e,now[0])
            store.record(SYMBOL,FIVE,tuple(ClosedBar(t,t+FIVE,*x) for t,*x in fives))
            with patch('live_signal_evidence.now_ms',return_value=now[0]):
                if recover and e==EXPECTED:
                    assert ev.sweep(bot,PAIR,now[0]) is None, 'C11_AKE_AUTOFILL_NEGATIVE_NOT_REPRODUCED'
                    recover_owned_gaps(store,oi,minutes,now,gaps,expected)
                basis,information=explain_sweep(ev,bot,PAIR,now[0])
                proposal=sweep_offer(basis)
            offers.append((e,proposal))
            print('C11_AKE_HISTORICAL_DISCOVERY',e,'OFFER' if proposal else 'NO_OFFER',
                  'BASIS' if basis else 'NO_BASIS',json.dumps(information),flush=True)
        found=[(t,o) for t,o in offers if o is not None]
        assert len(found)==1 and found[0][0]==EXPECTED, (
            'C11_AKE_HISTORICAL_FIRST_DIVERGENCE', 'expected one original unseeded offer',EXPECTED,
            'actual offers',[(t,o.symbol) for t,o in found])
        assert (found[0][1].symbol,found[0][1].episode_start)==(SYMBOL,CROSS)
        print('C11_HOSTED_AKE_ORIGINAL_UNSEEDED_OFFER',EXPECTED,flush=True)
        if recover and contiguous_quarters==40:
            execute_discovered_buy(store,found[0][1],now[0])
    finally:
        lane.close()
        oi.db.close()
        store.db.close()


if __name__=='__main__':
    discovery()
    discovery(recover=True)
    discovery(recover=True, contiguous_quarters=3)
    discovery(recover=True, contiguous_quarters=40)
