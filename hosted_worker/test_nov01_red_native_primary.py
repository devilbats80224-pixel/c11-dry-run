"""Replay the archived RED 11:15 Taipei NW15 verdict, not a synthetic signal."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N

from C11NativePaperCandidate import C11NativePaperCandidate
from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from c11_primary_decision_seam_v1.primary_seam import BoundOI, Scope
from historical_public_inputs import kline_day, oi_day, oi_24h_ratio

ROOT = Path('/nov01-public')
SYMBOL = 'REDUSDT'
PAIR = 'RED/USDT:USDT'
END = 1793502900000
LISTING = 1741276800000
WARM = tuple(date(2026, 10, 2) + timedelta(days=i) for i in range(31))
RECENT = (date(2026, 10, 31), date(2026, 11, 1))


def load(channel, day):
    raw = ROOT / f'{SYMBOL}-{channel}-{day.isoformat()}.zip'
    pin, name = Path(f'{raw}.CHECKSUM').read_text().split()
    assert name.lstrip('*') == raw.name and len(pin) == 64
    return raw.read_bytes(), pin


def rows(channel, days, *, lower=0, end=END):
    out = [ClosedBar(t,e,*map(float,x)) for day in days
           for t,e,*x in kline_day(*load(channel,day),SYMBOL,channel,day)
           if lower <= t and e <= end]
    assert out and out[-1].received_ms == end, ('C11_NOV01_RED_ARCHIVE_MISSING_TERMINAL',channel)
    return tuple(out)


def derive(store=None):
    now = END+1000
    owned=store is None
    store = CausalBars(":memory:") if owned else store
    AtrErCheckpoint(store)
    fact = N(symbol=SYMBOL,pair=PAIR,origin=LISTING,boundary=END)
    owner = N(store=store,check_store=lambda:None,tap=N(current=lambda x:x is fact),
              cold_delivery_window=lambda:True,cold_delivery_allows=lambda x:x is fact)

    def no_external(*_):
        raise AssertionError('C11_NOV01_RED_ATTEMPTED_NETWORK')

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
        assert seed is not None, 'C11_NOV01_RED_RETAINED_SEED_MISSING'
        # Load only the terminal quarter's actual native closed 5m bars. The
        # prior RPD checkpoint is derived from historical minutes in the owner.
        fives = rows('5m',RECENT,lower=END-QUARTER)
        store.record(SYMBOL,FIVE,fives)
        state = store.rpd_progress(SYMBOL,END,now)
        assert state is not None and state.next_open==END, 'C11_NOV01_RED_RPD_TERMINAL_GAP'
        primary = store.recent_primary(SYMBOL,END,now)
        signal = primary[2]
        assert signal is not None and signal.status=='NW15_PRIMARY_SIGNAL', (
            'C11_NOV01_RED_RAW_NW15_DIVERGENCE',signal)
        assert primary[1][-1].close==.1382, 'C11_NOV01_RED_ARCHIVE_PRICE_DIVERGENCE'
        vals = {t:v for d in RECENT for t,v in oi_day(*load('metrics',d),SYMBOL,d)}
        ratio = oi_24h_ratio(vals,END,now)
        assert ratio is not None, 'C11_NOV01_RED_USD_OI_UNAVAILABLE'
        print('C11_NOV01_RED_REAL_RAW_NW15_DERIVED',END,signal.status,
              'oi_ratio',str(ratio),'seed',seed.open_ms,flush=True)
        features = store.inputs(SYMBOL,END,now,primary=primary,state=state.closed())
        assert features is not None, ('C11_NOV01_RED_COMMITTED_RPD_DENIED',state.closed())
        bound = BoundOI(Scope(SYMBOL,END),ratio*Decimal(100),END,END+MINUTE)
        verdict = C11NativePaperCandidate.preview_primary(
            **features,bound_oi=bound,as_of_ms=now)
        assert verdict.state=='PRIMARY_SIGNAL_ONLY', ('C11_NOV01_RED_NATIVE_PRIMARY_DIVERGENCE',verdict)
        print('C11_NOV01_RED_NATIVE_PRIMARY_FROM_OFFICIAL_INPUTS',END,verdict.state,flush=True)
        return primary,state.closed(),ratio
    finally:
        lane.close()
        if owned:
            store.db.close()


if __name__=='__main__':
    derive()
