"""Replay the archived LA 20:15 Taipei NW15 verdict, not a synthetic signal."""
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
SYMBOL = 'LAUSDT'
PAIR = 'LA/USDT:USDT'
END = 1793535300000
LISTING = 1749114000000
WARM = tuple(date(2026, 10, 28) + timedelta(days=i) for i in range(5))
RECENT = (date(2026, 10, 31), date(2026, 11, 1))
OFFICIAL_ARCHIVE_PINS = {
    '1m-2026-10-28': '190b7ff574f315d0154160d5056f0a73d8665ae90e8f831fc9d90f73ac5bfe88',
    '1m-2026-10-29': 'a9080a8c7484f4a2878c799fae72b695ca06ff948b499ebda44d0f7b795e80b0',
    '1m-2026-10-30': '7f41734ea6ef5459293aa0ba43604fb49960333c2b815eeda208df84c38442c7',
    '1m-2026-10-31': 'bd5d751c09363100fdad1abfd355d228a8c63d5a12f8b0c7f0e5d8cfbffa41cb',
    '1m-2026-11-01': 'c90f41c179a0f1bc5017750a838b892aa2ae1ee3200930e023a23f598989bb6a',
    '5m-2026-11-01': '654117cd99697628c4cd01d91e7bb501cd721f02e40c209bcc4a52f4ed861d35',
    'metrics-2026-10-31': 'f9f2cf059587f97d0cae937b2e3c9b20ce41863bc684185d594b40000e808f24',
    'metrics-2026-11-01': '664c2ec7429596d291045343a6fcbecb4a6e9283efc0e36454f78361c3e82cdf',
}



def load(channel, day):
    raw = ROOT / f'{SYMBOL}-{channel}-{day.isoformat()}.zip'
    pin, name = Path(f'{raw}.CHECKSUM').read_text().split()
    assert name.lstrip('*') == raw.name and (pin == OFFICIAL_ARCHIVE_PINS[f'{channel}-{day.isoformat()}']
                if f'{channel}-{day.isoformat()}' in OFFICIAL_ARCHIVE_PINS
                else channel=='1h' and day==RECENT[-1] and len(pin)==64), (
        'C11_NOV01_LA_ARCHIVE_PIN_DIVERGENCE',channel,day)
    return raw.read_bytes(), pin


def rows(channel, days, *, lower=0):
    out = [ClosedBar(t,e,*map(float,x)) for day in days
           for t,e,*x in kline_day(*load(channel,day),SYMBOL,channel,day)
           if lower <= t and e <= END]
    assert out and out[-1].received_ms == END, ('C11_NOV01_LA_ARCHIVE_MISSING_TERMINAL',channel)
    return tuple(out)


def derive(store=None,*,execute_isolated=False):
    now = END+1000
    owned=store is None
    store = CausalBars(':memory:') if owned else store
    AtrErCheckpoint(store)
    fact = N(symbol=SYMBOL,pair=PAIR,origin=LISTING,boundary=END)
    owner = N(store=store,check_store=lambda:None,tap=N(current=lambda x:x is fact),
              cold_delivery_window=lambda:True,cold_delivery_allows=lambda x:x is fact)

    def no_external(*_):
        raise AssertionError('C11_NOV01_LA_ATTEMPTED_NETWORK')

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
        assert seed is not None and seed.open_ms==1793173500000, 'C11_NOV01_LA_RETAINED_SEED_MISSING'
        # Load only the terminal quarter's actual native closed 5m bars. The
        # prior RPD checkpoint is derived from historical minutes in the owner.
        fives = rows('5m',RECENT[1:],lower=END-QUARTER)
        store.record(SYMBOL,FIVE,fives)
        state = store.rpd_progress(SYMBOL,END,now)
        assert state is not None and state.next_open==END, 'C11_NOV01_LA_RPD_TERMINAL_GAP'
        primary = store.recent_primary(SYMBOL,END,now)
        signal = primary[2]
        assert signal is not None and signal.status=='NW15_PRIMARY_SIGNAL', (
            'C11_NOV01_LA_RAW_NW15_DIVERGENCE',signal)
        assert primary[1][-1].close==0.05793, 'C11_NOV01_LA_ARCHIVE_PRICE_DIVERGENCE'
        rpd_status,_=join(Scope(SYMBOL,END),now,[state.closed()])
        assert rpd_status=='PASS', ('C11_NOV01_LA_ORIGINAL_RPD_DIVERGENCE',rpd_status)
        vals = {t:v for d in RECENT for t,v in oi_day(*load('metrics',d),SYMBOL,d)}
        ratio = oi_24h_ratio(vals,END,now)
        assert vals[END-FIVE]==Decimal('3588823.809472') and vals[END-FIVE-86_400_000]==Decimal('2320765.42635'), (
            'C11_NOV01_LA_ORIGINAL_USD_OI_PAIR_DIVERGENCE')
        assert ratio is not None and ratio.quantize(Decimal('.000000000000001')) == Decimal('0.546396619289674'), (
            'C11_NOV01_LA_USD_OI_UNAVAILABLE_OR_WRONG')
        assert oi_24h_ratio({k:v for k,v in vals.items() if k != END-FIVE},END,now) is None, (
            'C11_NOV01_LA_FUTURE_METRIC_SUBSTITUTED_FOR_REQUIRED_AS_OF_POINT')
        print('C11_NOV01_LA_REAL_RAW_NW15_DERIVED',END,signal.status,rpd_status,
              'oi_ratio',str(ratio.quantize(Decimal('.000000000000001'))),'seed',seed.open_ms,flush=True)
        features = store.inputs(SYMBOL,END,now,primary=primary,state=state.closed())
        assert features is not None, ('C11_NOV01_LA_COMMITTED_RPD_DENIED',state.closed())
        bound = BoundOI(Scope(SYMBOL,END),ratio*Decimal(100),END,END+MINUTE)
        verdict = C11NativePaperCandidate.preview_primary(
            **features,bound_oi=bound,as_of_ms=now)
        assert verdict.state=='PRIMARY_SIGNAL_ONLY', ('C11_NOV01_LA_NATIVE_PRIMARY_DIVERGENCE',verdict)
        # Run the actual entry-trend callback on the 1m-derived frame. Its
        # policy inputs are the known public archive values above, not a
        # fabricated buy bit or a fill. Zero exchange methods are invoked.
        import pandas as pd
        quarters=store.strategy_quarters(SYMBOL,END-260*QUARTER,END-QUARTER,now,terminal_end=END)
        terminal=primary[0][-1]
        assert terminal.open_ms==END-QUARTER
        from closed_minute_basis import project_closed_minutes
        quarters=(*quarters,*project_closed_minutes(store,SYMBOL,QUARTER,END-QUARTER,END,now))
        assert len(quarters)==260, 'C11_NOV01_LA_NATIVE_FRAME_GRID'
        frame=pd.DataFrame([(r.open_ms,r.op,r.high,r.low,r.close,r.volume) for r in quarters],
                           columns=['date','open','high','low','close','volume'])
        frame['date']=pd.to_datetime(frame['date'],unit='ms',utc=True)
        strategy=C11NativePaperCandidate({'dry_run':True})
        strategy.primary_inputs=lambda pair:{**features,'bound_oi':bound,'as_of_ms':now} if pair==PAIR else None
        output=strategy.populate_entry_trend(frame,{'pair':PAIR})
        assert (int(output['enter_long'].iloc[-1]),output['enter_tag'].iloc[-1])==(1,'c11_primary'), (
            'C11_NOV01_LA_NATIVE_ENTRY_CALLBACK_DIVERGENCE')
        print('C11_NOV01_LA_NATIVE_PRIMARY_FROM_OFFICIAL_INPUTS',END,verdict.state,flush=True)
        result=(primary,state.closed(),ratio)
        if execute_isolated:
            from nov01_la_native_order import isolated_la
            isolated_la(store,result)
        return result
    finally:
        lane.close()
        if owned:
            store.db.close()


if __name__=='__main__':
    derive(execute_isolated=True)
