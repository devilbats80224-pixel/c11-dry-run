"""Only approved public/raw exchange inputs, not a strategy output importer."""
from datetime import date
from functools import lru_cache
from pathlib import Path

from historical_public_inputs import FIVE, WIDTHS, kline_day, oi_day, oi_24h_ratio

ROOT = Path('/c11-history-public')
SYMBOL = 'AKEUSDT'
DAY = date(2026, 10, 31)
PREVIOUS = date(2026, 10, 30)
KLINES = {
    '1m':'9ad1568a9a916c11f2af0a8b6329cb1d7401538a99cac414510f8f2c9299ac71',
    '5m':'1aa9b0390f68c04feb61ae84c9a96456297d71afb5ff90b83a0c26e3a9086533',
    '15m':'9d5a419598f94ef97043e147ff85d10eba759b9b43201100ea34086ce89892ad',
    '1h':'05e2d22d1b5c04983725670814643caa95e632b0e3f06717ef0e6404cf2db902',
}
METRICS = {
    DAY:'1f58b5da073964366074642c6140d14767f84c8fe9fea88d41367a95c8a108ad',
    PREVIOUS:'0c43606dc0ee60a6e89e87a5e0bb1a98c2e5acca74bc32bd566d655d28719585',
}


@lru_cache
def _kline_grid(tf):
    f = ROOT / f'{SYMBOL}-{tf}-{DAY}.zip'
    return {r[0]:r for r in kline_day(f.read_bytes(),KLINES[tf],SYMBOL,tf,DAY)}


def market_window(tf, start, end, as_of):
    width = WIDTHS[tf]
    if start >= end or start%width or end%width or end>as_of:
        raise ValueError('C11_HISTORY_CANDLE_LOOKAHEAD_OR_OFF_GRID')
    grid = _kline_grid(tf)
    out = []
    for t in range(start,end,width):
        r = grid.get(t)
        if r is None:
            raise ValueError(f'C11_HISTORY_CANDLE_GAP {tf} {t}')
        out.append((r[0],*(float(v) for v in r[2:])))
    return tuple(out)


@lru_cache
def _oi(quantity):
    values = {}
    for day,pin in METRICS.items():
        f=ROOT/f'{SYMBOL}-metrics-{day}.zip'
        values.update(oi_day(f.read_bytes(),pin,SYMBOL,day,quantity=quantity))
    return values


def quantity_at(clocks, as_of):
    values = _oi(True)
    out = []
    for t in clocks:
        if t+FIVE>as_of or t not in values:
            raise ValueError(f'C11_HISTORY_QUANTITY_NOT_VISIBLE {t}')
        out.append((t,str(values[t])))
    return tuple(out)


def historical_usd_ratio(clock, as_of):
    return oi_24h_ratio(_oi(False),clock,as_of)
