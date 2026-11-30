"""Derive the next archived native sweep without seeding expected orders."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch

from archived_routes import sweep_offer
from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from historical_public_inputs import kline_day, oi_day
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore
from oi_deficit import read_owned_oi_tape

ROOT = Path('/nov01-public')
SYM = 'QUSDT'
PAIR = 'Q/USDT:USDT'
LISTING = 1756798200000
CROSS = 1793495400000
EXPECTED = 1793496900000
DAYS = tuple(date(2026, 10, 2) + timedelta(days=i) for i in range(31))
OI_DAYS = (date(2026, 10, 30), date(2026, 10, 31), date(2026, 11, 1))


def load(channel, day):
    f = ROOT / f'{SYM}-{channel}-{day.isoformat()}.zip'
    checksum, name = Path(f'{f}.CHECKSUM').read_text().split()
    assert name.lstrip('*') == f.name and len(checksum) == 64
    return f.read_bytes(), checksum


def derive(store=None):
    own_store = store is None
    rows = []
    for day in DAYS:
        blob, pin = load('1m', day)
        for opened, closed, *values in kline_day(blob, pin, SYM, '1m', day):
            if closed <= EXPECTED:
                rows.append(ClosedBar(opened, closed, *map(float, values)))
    assert all(a.open_ms + MINUTE == b.open_ms for a, b in zip(rows, rows[1:]))
    assert rows[-1].received_ms == EXPECTED
    values = {t: v for day in OI_DAYS for t, v in oi_day(*load('metrics', day), SYM, day)}
    store = CausalBars(':memory:') if own_store else store
    oi = ObserverStore(':memory:')
    AtrErCheckpoint(store)
    now = [CROSS]
    candidate = N(symbol=SYM)
    bot = N(exchange=N(markets={PAIR: {'id': SYM, 'info': {'onboardDate': LISTING}}}),
            position_observer=N(store=oi), policy=N(bars=store),
            feed=N(candidate=lambda _: candidate), observed_ranked=lambda f: f is candidate)
    fact = N(symbol=SYM, pair=PAIR, origin=LISTING, boundary=(CROSS+QUARTER-1)//QUARTER*QUARTER)
    owner = N(store=store, check_store=lambda: None, tap=N(current=lambda x: x is fact),
              cold_delivery_window=lambda: True, cold_delivery_allows=lambda x: x is fact)

    def no_external(*_):
        raise AssertionError('C11_NOV01_Q_ATTEMPTED_NETWORK')

    lane = AutoColdAdmission(lambda: now[0], no_external)
    route = RuntimeRouteEvidence(None)
    try:
        cursor, sourced, found = 0, set(), []
        incoming = None
        for end in range(CROSS-FIVE, EXPECTED+FIVE, FIVE):
            now[0] = end + 1000
            beginning = cursor
            while cursor < len(rows) and rows[cursor].received_ms <= end:
                cursor += 1
            store.record(SYM, MINUTE, tuple(rows[beginning:cursor]))
            assert not store.range(SYM, MINUTE, end, end+MINUTE, now[0])
            for t in (end-FIVE-86_400_000, end-FIVE):
                if t not in sourced:
                    assert t in values, ('C11_NOV01_Q_USD_OI_INPUT_GAP', t)
                    raw = f'[{{"symbol":"{SYM}","timestamp":{t},"sumOpenInterestValue":"{values[t]}"}}]'
                    oi.record_usd_oi(SYM, t, t, now[0], now[0], raw.encode())
                    sourced.add(t)
            tape, missing = read_owned_oi_tape(oi, SYM, end, now[0])
            assert not missing, ('C11_NOV01_Q_NATIVE_OI_EPISODE_GAP', end, missing)
            ratio = tape.ratio(end)
            assert ratio is not None
            if end == CROSS:
                assert tape.episode(end) == CROSS and abs(ratio-Decimal('.26524')) < Decimal('.0001')
                assert lane.offer_retained(owner, fact) == 'AUTO_RETAINED_MINUTES_QUEUED'
                lane.tick(owner, prepare_only=True)
                lane.active[2].result(timeout=45)
                lane.tick(owner, ready_only=True)
                assert store.contract_segment(SYM, LISTING, now[0]) is not None
            if ratio < Decimal('.20'):
                continue
            with patch('live_signal_evidence.now_ms', return_value=now[0]):
                basis = route.sweep(bot, PAIR, now[0])
                offer = sweep_offer(basis)
            if offer is not None:
                found.append((end, offer.episode_start, offer.close))
                incoming = offer
            print('C11_NOV01_Q_NATIVE_SWEEP_CLOCK', end, bool(basis), bool(offer), flush=True)
        assert found == [(EXPECTED, CROSS, .03157)], ('C11_NOV01_Q_NATIVE_SWEEP_DIVERGENCE', found)
        print('C11_NOV01_Q_NATIVE_SWEEP_OFFER_FROM_OFFICIAL_INPUTS', found[0], flush=True)
        return incoming
    finally:
        lane.close()
        oi.db.close()
        if own_store:
            store.db.close()


if __name__ == '__main__':
    derive()
