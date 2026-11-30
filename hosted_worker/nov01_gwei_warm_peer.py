"""Real GWEI warm source and route verdict in the AKE native wallet fixture."""
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch

from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import ClosedBar, FIVE, MINUTE, QUARTER
from historical_public_inputs import kline_day, oi_day
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore
from oi_deficit import read_owned_oi_tape

ROOT = Path('/nov01-public')
SYMBOL = 'GWEIUSDT'
PAIR = 'GWEI/USDT:USDT'
LISTING = 1769664600000
CROSS = 1793472900000
WARM = tuple(date(2026, 10, 2) + timedelta(days=i) for i in range(30))
METRICS = tuple(date(2026, 10, i) for i in range(25, 32))


def raw(day, kind):
    path = ROOT / f'{SYMBOL}-{kind}-{day.isoformat()}.zip'
    pin, name = Path(f'{path}.CHECKSUM').read_text().split()
    assert name.lstrip('*') == path.name and len(pin) == 64
    return path.read_bytes(), pin


def warm(store, wall):
    rows = []
    for day in WARM:
        blob, pin = raw(day, '1m')
        for t, close, *x in kline_day(blob, pin, SYMBOL, '1m', day):
            if close <= CROSS:
                rows.append(ClosedBar(t, close, *map(float, x)))
    assert rows[-1].received_ms == CROSS
    assert all(a.open_ms + MINUTE == b.open_ms for a, b in zip(rows, rows[1:]))
    assert not store.range(SYMBOL, MINUTE, CROSS, CROSS + MINUTE, wall)
    AtrErCheckpoint(store)
    store.record(SYMBOL, MINUTE, tuple(rows))

    def no_external(*_):
        raise AssertionError('C11_NOV01_GWEI_WARM_ATTEMPTED_NETWORK')

    fact = N(symbol=SYMBOL, pair=PAIR, origin=LISTING,
             boundary=(CROSS + QUARTER - 1)//QUARTER*QUARTER)
    owner = N(store=store, check_store=lambda: None, tap=N(current=lambda x: x is fact),
              cold_delivery_window=lambda: True, cold_delivery_allows=lambda x: x is fact)
    lane = AutoColdAdmission(lambda: wall, no_external)
    try:
        stage = lane.offer_retained(owner, fact)
        assert stage == 'AUTO_RETAINED_MINUTES_QUEUED', ('C11_NOV01_GWEI_WARM_STAGE', stage)
        lane.tick(owner, prepare_only=True)
        lane.active[2].result(timeout=45)
        lane.tick(owner, ready_only=True)
        seed = store.contract_segment(SYMBOL, LISTING, wall)
        assert seed is not None, 'C11_NOV01_GWEI_RETAINED_SEED_MISSING'
        print('C11_NOV01_GWEI_NATIVE_RETAINED_SEED', len(rows), seed.open_ms, flush=True)
    finally:
        lane.close()


def before_ake_entry(bot, store, explain_sweep):
    """Use the same initialized native wallet that is about to buy AKE."""
    from freqtrade.persistence import Trade, Order

    assert Trade.get_trades().all() == [] and Order.session.query(Order).count() == 0
    assert bot.wallets.get_available_stake_amount() == 1000.
    wall = CROSS + 1000
    warm(store, wall)
    oi = ObserverStore(':memory:')
    try:
        for day in METRICS:
            blob, pin = raw(day, 'metrics')
            for t, value in oi_day(blob, pin, SYMBOL, day):
                if t + FIVE <= CROSS:
                    row = f'[{{"symbol":"{SYMBOL}","timestamp":{t},"sumOpenInterestValue":"{value}"}}]'
                    oi.record_usd_oi(SYMBOL, t, t, t+FIVE, t+FIVE, row.encode())
        tape, missing = read_owned_oi_tape(oi, SYMBOL, CROSS, wall)
        ratio, onset = tape.ratio(CROSS), tape.episode(CROSS)
        assert not missing and onset is not None, ('C11_NOV01_GWEI_OI_ONSET_NOT_PROVED', missing)
        assert abs(ratio - Decimal('.22348')) < Decimal('.0001')
        prior_feed, prior_rank = bot.feed, bot.observed_ranked
        eligible = N(symbol=SYMBOL)
        try:
            bot.exchange._markets[PAIR] = {'id': SYMBOL, 'info': {'onboardDate': LISTING}}
            bot.position_observer = N(store=oi)
            bot.feed = N(candidate=lambda pair: eligible if pair == PAIR else prior_feed.candidate(pair))
            bot.observed_ranked = lambda f: f is eligible or prior_rank(f)
            with patch('live_signal_evidence.now_ms', return_value=wall):
                basis, diag = explain_sweep(RuntimeRouteEvidence(None), bot, PAIR, wall)
            assert basis is None, 'C11_NOV01_GWEI_UNEXPECTED_SWEEP_BASIS'
            # Only a confirmed route veto or a proved empty pulse is a verdict;
            # no seed, OI hole, missing lookback, or nonconvergence is not.
            known_veto = (bool(diag.get('alternatives')) or diag.get('raw_nw5_in_episode', 0) > 0
                          or diag.get('nw15_in_episode', 0) > 0
                          or (diag.get('pulse_count') == 0 and
                              'len(found)' in diag.get('statement', '')))
            assert known_veto, ('C11_NOV01_GWEI_ROUTE_NOT_RESOLVED', diag)
            assert Trade.get_trades().all() == [] and Order.session.query(Order).count() == 0
            assert bot.wallets.get_available_stake_amount() == 1000.
            print('C11_NOV01_GWEI_NATIVE_SWEEP_NO_OFFER_SAME_WALLET', CROSS, onset, diag, flush=True)
        finally:
            bot.feed, bot.observed_ranked = prior_feed, prior_rank
            bot.exchange._markets.pop(PAIR, None)
            del bot.position_observer
    finally:
        oi.db.close()
