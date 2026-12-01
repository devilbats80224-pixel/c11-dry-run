"""Replay the archived POWR 15:45 Taipei NW15 verdict, not a synthetic signal."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N

from C11NativePaperCandidate import C11NativePaperCandidate
from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from c11_primary_decision_seam_v1.exact_rpd5_join import join
from c11_primary_decision_seam_v1.primary_seam import BoundOI, Scope
from historical_public_inputs import kline_day, oi_day, oi_24h_ratio

ROOT = Path('/nov01-public')
SYMBOL = 'POWRUSDT'
PAIR = 'POWR/USDT:USDT'
END = 1793519100000
LISTING = 1698373800000
WARM = tuple(date(2026, 10, 28) + timedelta(days=i) for i in range(5))
RECENT = (date(2026, 10, 31), date(2026, 11, 1))
OFFICIAL_ARCHIVE_PINS = {
    '1h-2026-11-01': 'c8e740d8c9cf9dd63e40c2abbc640fe73f560aa5b6e181de6f7ad3019da90975',
    '1m-2026-10-28': 'df5cdc016bd790cc13738f9b87d72d03e58f31f22a69b69ae14882074379303f',
    '1m-2026-10-29': '0b9460abf066502f0f005686f3bfbdff03fa539d883a41c4ae2a58077612cce3',
    '1m-2026-10-30': '7a8ffac5c66340032e6453f2e52a12aadd30d4f12dcead3483d82bd5ea788d97',
    '1m-2026-10-31': '138a333e208d1981ee56628ea42f37d78d0ef2be98a48baf58c062e0e0e39134',
    '1m-2026-11-01': '2e8161f6baada629a3777a83f3274c6dc96b899e9a70dc2af39a4b97f36dd730',
    '5m-2026-11-01': '0b9c49c5e7a7f36964473cf3351179c2cbaea70d9c6435700a9655afdf50caef',
    'metrics-2026-10-31': '28d01875e6e0d229ff37b7d233919b2d1f51a0192f716594fe4e0081b4109ce8',
    'metrics-2026-11-01': 'e8af8e853d71072746f7cf3ce1f2858f66b44a18cdafa526783fd092d201a42c',
}



def load(channel, day):
    raw = ROOT / f'{SYMBOL}-{channel}-{day.isoformat()}.zip'
    pin, name = Path(f'{raw}.CHECKSUM').read_text().split()
    assert name.lstrip('*') == raw.name and pin == OFFICIAL_ARCHIVE_PINS[f'{channel}-{day.isoformat()}'], (
        'C11_NOV01_POWR_ARCHIVE_PIN_DIVERGENCE',channel,day)
    return raw.read_bytes(), pin


def rows(channel, days, *, lower=0):
    out = [ClosedBar(t,e,*map(float,x)) for day in days
           for t,e,*x in kline_day(*load(channel,day),SYMBOL,channel,day)
           if lower <= t and e <= END]
    assert out and out[-1].received_ms == END, ('C11_NOV01_POWR_ARCHIVE_MISSING_TERMINAL',channel)
    return tuple(out)


def derive(store=None):
    now = END+1000
    own = store is None
    if own:
        store = CausalBars(':memory:')
    AtrErCheckpoint(store)
    fact = N(symbol=SYMBOL,pair=PAIR,origin=LISTING,boundary=END)
    owner = N(store=store,check_store=lambda:None,tap=N(current=lambda x:x is fact),
              cold_delivery_window=lambda:True,cold_delivery_allows=lambda x:x is fact)

    def no_external(*_):
        raise AssertionError('C11_NOV01_POWR_ATTEMPTED_NETWORK')

    lane = AutoColdAdmission(lambda:now,no_external)
    try:
        minute = rows('1m',WARM)
        assert all(a.open_ms+MINUTE==b.open_ms for a,b in zip(minute,minute[1:]))
        store.record(SYMBOL,MINUTE,minute)
        assert not store.range(SYMBOL,MINUTE,END,END+MINUTE,now)
        assert lane.offer_retained(owner,fact)=='AUTO_RETAINED_MINUTES_QUEUED'
        lane.tick(owner,prepare_only=True)
        lane.active[2].result(timeout=45)
        lane.tick(owner,ready_only=True)
        seed = store.contract_segment(SYMBOL,LISTING,now)
        assert seed is not None and seed.open_ms==1793157300000, 'C11_NOV01_POWR_RETAINED_SEED_MISSING'
        # Load only the terminal quarter's actual native closed 5m bars. The
        # prior RPD checkpoint is derived from historical minutes in the owner.
        fives = rows('5m',RECENT[1:],lower=END-QUARTER)
        store.record(SYMBOL,FIVE,fives)
        state = store.rpd_progress(SYMBOL,END,now)
        assert state is not None and state.next_open==END, 'C11_NOV01_POWR_RPD_TERMINAL_GAP'
        primary = store.recent_primary(SYMBOL,END,now)
        signal = primary[2]
        assert signal is not None and signal.status=='NW15_PRIMARY_SIGNAL', (
            'C11_NOV01_POWR_RAW_NW15_DIVERGENCE',signal)
        assert primary[1][-1].close==0.06264, 'C11_NOV01_POWR_ARCHIVE_PRICE_DIVERGENCE'
        rpd_status,_=join(Scope(SYMBOL,END),now,[state.closed()])
        assert rpd_status=='PASS', ('C11_NOV01_POWR_ORIGINAL_RPD_DIVERGENCE',rpd_status)
        vals = {t:v for d in RECENT for t,v in oi_day(*load('metrics',d),SYMBOL,d)}
        ratio = oi_24h_ratio(vals,END,now)
        assert vals[END-FIVE]==Decimal('3276878.98307') and vals[END-FIVE-86_400_000]==Decimal('1192863.4992924'), (
            'C11_NOV01_POWR_ORIGINAL_USD_OI_PAIR_DIVERGENCE')
        assert ratio is not None and ratio.quantize(Decimal('.000000000000001')) == Decimal('1.747069538982311'), (
            'C11_NOV01_POWR_USD_OI_UNAVAILABLE_OR_WRONG')
        assert oi_24h_ratio({k:v for k,v in vals.items() if k != END-FIVE},END,now) is None, (
            'C11_NOV01_POWR_FUTURE_METRIC_SUBSTITUTED_FOR_REQUIRED_AS_OF_POINT')
        print('C11_NOV01_POWR_REAL_RAW_NW15_DERIVED',END,signal.status,rpd_status,
              'oi_ratio',str(ratio.quantize(Decimal('.000000000000001'))),'seed',seed.open_ms,flush=True)
        features = store.inputs(SYMBOL,END,now,primary=primary,state=state.closed())
        assert features is not None, ('C11_NOV01_POWR_COMMITTED_RPD_DENIED',state.closed())
        bound = BoundOI(Scope(SYMBOL,END),ratio*Decimal(100),END,END+MINUTE)
        verdict = C11NativePaperCandidate.preview_primary(
            **features,bound_oi=bound,as_of_ms=now)
        assert verdict.state=='PRIMARY_SIGNAL_ONLY', ('C11_NOV01_POWR_NATIVE_PRIMARY_DIVERGENCE',verdict)
        # Run the actual entry-trend callback on the 1m-derived frame. Its
        # policy inputs are the known public archive values above, not a
        # fabricated buy bit or a fill. Zero exchange methods are invoked.
        import pandas as pd
        quarters=store.strategy_quarters(SYMBOL,END-260*QUARTER,END-QUARTER,now,terminal_end=END)
        terminal=primary[0][-1]
        assert terminal.open_ms==END-QUARTER
        from closed_minute_basis import project_closed_minutes
        quarters=(*quarters,*project_closed_minutes(store,SYMBOL,QUARTER,END-QUARTER,END,now))
        assert len(quarters)==260, 'C11_NOV01_POWR_NATIVE_FRAME_GRID'
        frame=pd.DataFrame([(r.open_ms,r.op,r.high,r.low,r.close,r.volume) for r in quarters],
                           columns=['date','open','high','low','close','volume'])
        frame['date']=pd.to_datetime(frame['date'],unit='ms',utc=True)
        strategy=C11NativePaperCandidate({'dry_run':True})
        strategy.primary_inputs=lambda pair:{**features,'bound_oi':bound,'as_of_ms':now} if pair==PAIR else None
        output=strategy.populate_entry_trend(frame,{'pair':PAIR})
        assert (int(output['enter_long'].iloc[-1]),output['enter_tag'].iloc[-1])==(1,'c11_primary'), (
            'C11_NOV01_POWR_NATIVE_ENTRY_CALLBACK_DIVERGENCE')
        print('C11_NOV01_POWR_NATIVE_PRIMARY_FROM_OFFICIAL_INPUTS',END,verdict.state,flush=True)
        if own:
            prove_powr_exit_decision(store)
        return primary,state.closed(),ratio
    finally:
        lane.close()
        if own:
            store.db.close()


def prove_powr_exit_decision(store):
    """Use a documented original entry, not an isolated wallet or trade."""
    from causal_bars import HOUR
    from causal_exit_basis import CausalExitBasis, Holding, contour_context, live_choice
    from closed_minute_basis import project_closed_minutes
    from c11_native_rules import archived_buffered_liquidation
    from live_signal_evidence import RuntimeRouteEvidence
    from native_protection import FeatureSpan
    from observer_store import ObserverStore
    from unittest.mock import patch

    exit_end=1793525520000
    active=exit_end-MINUTE
    published=1793525400000
    stop=.0649
    entry=.06264
    qty=22872.
    margin=286.540416
    hard=.05889
    tick=.00001
    buffer=archived_buffered_liquidation(N(tiers=[dict(minNotional=0,maintenanceMarginRate=.015,maintAmt=0)],
                                          price=entry,meta={'tick':tick}),qty,margin)
    assert 0<buffer<hard<entry and qty*entry/5==margin
    day=RECENT[-1]
    replay={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load('1m',day),SYMBOL,'1m',day)
              if END<e<=exit_end}
    hours={e:ClosedBar(t,e,*map(float,x)) for t,e,*x in kline_day(*load('1h',day),SYMBOL,'1h',day)
              if END//HOUR*HOUR-HOUR<=e<=active}
    assert tuple(replay)==tuple(range(END+MINUTE,exit_end+MINUTE,MINUTE))
    # Initial native booking was first observed inside its order minute.
    # Exclude that in-progress entry minute exactly as the original C11
    # replay ownership does; it is still public context for later windows.
    first=END+MINUTE
    from dataclasses import replace
    start=Holding.start(END,entry,hard)
    state=replace(start,old=replace(start.old,last_E=first),atr=replace(start.atr,last_E=first))
    bot=N(policy=N(bars=store,facts=N(features=FeatureSpan(store,None))),
          exchange=N(markets={PAIR:dict(id=SYMBOL,info={'onboardDate':LISTING})}))
    # This object carries only archived identity for the native recurrence;
    # it is not a Trade, SQLite position, order or authorization.
    reference=N(pair=PAIR,open_rate=entry)
    observer=ObserverStore(':memory:')
    try:
        for t,q in oi_day(*load('metrics',day),SYMBOL,day,quantity=True):
            if END<=t and t+FIVE-1<=active:
                observer.quantity(SYMBOL,t,t,t+FIVE-1,dict(symbol=SYMBOL,timestamp=t,sumOpenInterest=str(q)))
        owner=RuntimeRouteEvidence(N(weak=observer.weak_quantity_pair)).holding
        initial=END//HOUR*HOUR
        store.record(SYMBOL,HOUR,(hours[initial-HOUR],hours[initial]))
        # Terminal entry projections are available for feature continuation.
        for w in (FIVE,QUARTER):
            if not store.range(SYMBOL,w,END-w,END,END+1000):
                store.record(SYMBOL,w,project_closed_minutes(store,SYMBOL,w,END-w,END,END+1000))
        for e in range(END+MINUTE,active+MINUTE,MINUTE):
            now=e+1000
            store.record(SYMBOL,MINUTE,(replay[e],))
            for w in (FIVE,QUARTER):
                if e%w==0:
                    projected=project_closed_minutes(store,SYMBOL,w,e-w,e,now)
                    assert len(projected)==1, ('C11_NOV01_POWR_EXIT_AGGREGATE_GAP',e,w)
                    store.record(SYMBOL,w,projected)
            if e%HOUR==0:
                store.record(SYMBOL,HOUR,(hours[e],))
            if e<=first:
                continue
            with patch('time.time_ns',return_value=now*1_000_000):
                successor=owner._step(bot,reference,SYMBOL,state,replay[e],tick,buffer,False,now)
            assert successor and not successor.blocked, (
                'C11_NOV01_POWR_EXIT_FIRST_HOLD_DIVERGENCE',e,successor and successor.blocked)
            state=successor
            if e==published:
                assert state.atr.guard.loss.author_armed and state.atr.published==stop, (
                   'C11_NOV01_POWR_ORIGINAL_TRAIL_NOT_PUBLISHED',e,state.atr.published)
        witness=replay[exit_end]
        assert (witness.op,witness.low)==(.06511,.06478) and witness.low<=stop<witness.op
        now=active+20_000
        assert not store.range(SYMBOL,MINUTE,active,exit_end,now), 'C11_NOV01_POWR_EXIT_SAW_UNCLOSED_CANDLE'
        previous,highs=contour_context(store,SYMBOL,active,now)
        basis=CausalExitBasis(0,PAIR,END,active,state,previous,highs)
        assert live_choice(basis,witness.op,.06503) is None, 'C11_NOV01_POWR_PREVIOUS_ABOVE_TRAIL_EXITED'
        assert live_choice(basis,witness.op,stop)==('ORIGINAL_ARMED_TRAIL_INTRABAR',stop), (
            'C11_NOV01_POWR_ORIGINAL_TRAIL_OUTCOME_DIVERGENCE',state.floor())
        # Official funding archive receipt SHA-256 454c1370...77b3.
        # Only its 08:00:00.003 UTC row is within the position interval.
        funding_time=1793520000003
        assert END<funding_time<exit_end
        d=Decimal
        amount=d('22872')
        funding=amount*d('.00975809')*d('.06237')
        fees=amount*(d('.06264')+d('.0649'))*d('.0005')
        net=amount*(d('.0649')-d('.06264'))-fees+funding
        assert funding.quantize(d('.00000000000001'))==d('13.92017534051760')
        assert net.quantize(d('.00000001'))==d('64.15234790')
        assert d('902.74470759')+net.quantize(d('.00000001'))==d('966.89705549')
        assert d('966.89705549')-d('49.97312')==d('916.92393549')
        print('C11_NOV01_POWR_ORIGINAL_TRAIL_CAUSAL_NO_ORDER_PASS',exit_end,
              str(funding),str(net),flush=True)
    finally:
        observer.db.close()


if __name__=='__main__':
    derive()
