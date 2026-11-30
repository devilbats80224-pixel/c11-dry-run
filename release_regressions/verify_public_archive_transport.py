"""Compare a GitHub runner's official market ZIP bytes to prior pinned public source."""
from datetime import date
from pathlib import Path
import sys

from historical_public_inputs import DAY, FIVE, kline_day, oi_24h_ratio, oi_day

SYMBOL = 'AKEUSDT'
OCT = ('2026-10-31', '1f58b5da073964366074642c6140d14767f84c8fe9fea88d41367a95c8a108ad')
NOV = ('2026-11-01', '1e3b0e8f227164972d07b125c0b599062b4f90273a831c1a51d89f47d25a2342')
KLINE_PIN = '46bf11b33f9e552dc5f696f490329b0dead4dfda5a2783654afe78a5c3701e03'


def verify(root):
    points = {}
    days = []
    for day, pin in (OCT, NOV):
        file = root / f'{SYMBOL}-metrics-{day}.zip'
        one = dict(oi_day(file.read_bytes(), pin, SYMBOL, date.fromisoformat(day)))
        assert len(one) == 288, ('C11_HISTORICAL_OI_DAY_INCOMPLETE', day, 288, len(one))
        points.update(one)
        days.append(one)
    market = root / f'{SYMBOL}-1m-{NOV[0]}.zip'
    bars = list(kline_day(market.read_bytes(), KLINE_PIN, SYMBOL, '1m', date.fromisoformat(NOV[0])))
    assert len(bars) == 1440, ('C11_HISTORICAL_KLINE_DAY_INCOMPLETE', 1440, len(bars))
    assert all(a[1] == b[0] for a,b in zip(bars, bars[1:])), 'C11_HISTORICAL_KLINE_GRID_GAP'
    clocks = [e + FIVE for e in days[1] if e-DAY in days[0]]
    actual = sum(oi_24h_ratio(points,e,e) is not None for e in clocks)
    assert actual == 288, ('C11_HISTORICAL_OI_24H_SOURCE_INCOMPLETE',288,actual)
    print('C11_HOSTED_PUBLIC_ARCHIVE_TRANSPORT_PASS market_bars=1440 causal_oi_clocks=288', flush=True)


if __name__ == '__main__':
    verify(Path(sys.argv[1]))
