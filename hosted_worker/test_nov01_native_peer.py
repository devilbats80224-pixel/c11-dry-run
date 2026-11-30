"""Two real archived inputs reach the native route, with no injected order."""
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch

from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE
from historical_public_inputs import DAY, kline_day, oi_24h_ratio, oi_day
from live_signal_evidence import RuntimeRouteEvidence
from nov01_native_ingress import deliver
from observer_store import ObserverStore

ARCHIVE = Path('/nov01-public')
START = 1793462400000
CROSS = 1793472900000
END = 1793474100000
PAIRS = {'AKEUSDT': ('AKE/USDT:USDT', 1758889800000),
         'GWEIUSDT': ('GWEI/USDT:USDT', 1769664600000)}


def content(symbol, channel, day, parser):
    name = f'{symbol}-{channel}-{day}.zip'
    pin, announced = (ARCHIVE / (name + '.CHECKSUM')).read_text().split()
    assert announced.lstrip('*') == name and len(pin) == 64
    return parser((ARCHIVE / name).read_bytes(), pin, symbol, date.fromisoformat(day))


def minute_rows(symbol):
    def candles(blob, pin, sym, day):
        return kline_day(blob, pin, sym, '1m', day)
    for row in content(symbol, '1m', '2026-10-31', candles):
        if START - 3_600_000 <= row[0] < END:
            opened, closed, *prices = row
            yield ClosedBar(opened, closed, *map(float, prices))


def main():
    values, feeds = {}, {}
    for symbol in PAIRS:
        values[symbol] = {t: v for day in ('2026-10-30', '2026-10-31')
                          for t, v in content(symbol, 'metrics', day, oi_day)}
        feeds[symbol, MINUTE] = tuple(minute_rows(symbol))
    store, oi = CausalBars(':memory:'), ObserverStore(':memory:')
    eligible, probed = {}, set()
    markets = {pair: {'id': symbol, 'info': {'onboardDate': listing}}
               for symbol, (pair, listing) in PAIRS.items()}
    route = RuntimeRouteEvidence(None)

    def read_pair(pair):
        probed.add(pair)
        return eligible.get(pair)

    bot = N(exchange=N(markets=markets), policy=N(bars=store), position_observer=N(store=oi),
            feed=N(candidate=read_pair), observed_ranked=lambda row: row in eligible.values())
    known = set()
    try:
        idx = {key: 0 for key in feeds}
        for e in range(START, END + FIVE, FIVE):
            batch = {}
            for key, rows in feeds.items():
                start, cursor = idx[key], idx[key]
                while cursor < len(rows) and rows[cursor].received_ms <= e:
                    cursor += 1
                batch[key] = rows[start:cursor]
                idx[key] = cursor
            deliver(store, batch)
            eligible.clear()
            for symbol, (pair, _) in PAIRS.items():
                ratio = oi_24h_ratio(values[symbol], e, e)
                if ratio is not None and ratio >= Decimal('.20'):
                    eligible[pair] = N(symbol=symbol)
                for t in (e - FIVE - DAY, e - FIVE):
                    if (symbol, t) not in known and t in values[symbol]:
                        value = values[symbol][t]
                        raw = f'[{{"symbol":"{symbol}","timestamp":{t},"sumOpenInterestValue":"{value}"}}]'
                        oi.record_usd_oi(symbol, t, t, e, e, raw.encode())
                        known.add((symbol, t))
                assert not store.range(symbol, MINUTE, e, e + MINUTE, e)
            if e == CROSS:
                assert set(eligible) == set(markets), ('C11_NOV01_PEER_OI_EXPECTATION', tuple(eligible))
                assert abs(oi_24h_ratio(values['AKEUSDT'], e, e) - Decimal('.20386')) < Decimal('.0001')
                assert abs(oi_24h_ratio(values['GWEIUSDT'], e, e) - Decimal('.22348')) < Decimal('.0001')
                with patch('live_signal_evidence.now_ms', return_value=e + 1000):
                    # This bounded case has no retained contract segment, so
                    # reaching the callback is NOT proof of a no-signal rule.
                    assert all(route.sweep(bot, pair, e + 1000) is None for pair in eligible)
                assert probed == set(markets)
                print('C11_NOV01_REAL_PEER_CALLBACKS_REACHED_WITHOUT_RETAINED_SEED',
                      'AKEUSDT,GWEIUSDT', e, flush=True)
        assert len(known) > 0 and all(idx[k] == len(v) for k, v in feeds.items())
    finally:
        oi.db.close()
        store.db.close()


if __name__ == '__main__':
    main()
