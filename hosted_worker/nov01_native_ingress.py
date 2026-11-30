"""Replay market-only inputs for the 2026-11-01 Taipei test window.

This phase validates native candle admission, not the candidate roster, signals,
orders, or wallet. It cannot invent the quote field omitted by the 1m export.
"""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path

from causal_bars import CausalBars, ClosedBar, FIVE, HOUR, MINUTE, QUARTER

LO = 1793462400000
HI = LO + 86_400_000
WIDTHS = {'1m': MINUTE, '5m': FIVE, '15m': QUARTER, '1h': HOUR}
SYMBOLS = ('AKEUSDT', 'LAUSDT', 'POWRUSDT', 'QUSDT', 'REDUSDT', 'RSRUSDT')
SCALARS = ('open', 'high', 'low', 'close', 'volume', 'quote_volume')


def checked(path, pin):
    if sha256(path.read_bytes()).hexdigest() != pin:
        raise ValueError('C11_NOV01_INPUT_PIN_MISMATCH')


def market_rows(path, pin, width):
    import pyarrow as pa
    import pyarrow.feather as feather

    checked(path, pin)
    table = feather.read_table(path, memory_map=True, use_threads=False)
    if not set(SCALARS).issubset(table.column_names):
        raise ValueError('C11_NOV01_RAW_QUOTE_MISSING')
    opened = table['date'].cast(pa.timestamp('ms', tz='UTC')).cast(pa.int64()).to_pylist()
    values = [table[k].to_pylist() for k in SCALARS]
    selected = [(t, tuple(row)) for t, *row in zip(opened, *values) if LO <= t < HI]
    if [r[0] for r in selected] != list(range(LO, HI, width)):
        raise ValueError('C11_NOV01_CLOSED_CLOCK_GAP_DUPLICATE_OR_UNSORTED')
    return tuple(ClosedBar(t, t + width, *map(float, x)) for t, x in selected)


def deliver(store, feeds):
    """Publish one synchronized batch per close; check no next batch is visible."""
    events = sorted((r.received_ms, symbol, width, r.open_ms, r)
                    for (symbol, width), rows in feeds.items() for r in rows)
    counts = Counter()
    for end, grouped in groupby(events, lambda e: e[0]):
        for _, symbol, width, opened, row in grouped:
            if store.range(symbol, width, opened, opened + width, end - 1):
                raise ValueError('C11_NOV01_EARLY_BAR_VISIBLE')
            store.record(symbol, width, (row,))
            if store.range(symbol, width, opened, opened + width, end) != (row,):
                raise ValueError('C11_NOV01_NATIVE_READBACK_MISMATCH')
            counts[(symbol, width)] += 1
    return counts


def main():
    arg = ArgumentParser()
    arg.add_argument('receipt', type=Path)
    arg.add_argument('receipt_sha')
    args = arg.parse_args()
    checked(args.receipt, args.receipt_sha)
    source = {r['symbol']: r for r in json.loads(args.receipt.read_bytes()) if r['status'] == 'READY'}
    feeds, missing = {}, []
    for symbol in SYMBOLS:
        for key, width in WIDTHS.items():
            spec = source[symbol]['frames'][key]
            try:
                feeds[symbol, width] = market_rows(Path(spec['path']), spec['sha256'], width)
            except ValueError as exc:
                if str(exc) != 'C11_NOV01_RAW_QUOTE_MISSING':
                    raise
                missing.append((symbol, key, str(exc)))
    if not feeds:
        raise ValueError('C11_NOV01_NO_NATIVE_INPUT')
    store = CausalBars(':memory:')
    try:
        counts = deliver(store, feeds)
    finally:
        store.db.close()
    print(json.dumps({'status': 'NATIVE_CANDLE_INGRESS_ONLY',
                      'range_ms': [LO, HI],
                      'persisted': [[s, w, c] for (s, w), c in sorted(counts.items())],
                      'missing': missing, 'roster_oi_wallet_strategy': 'NOT_RUN'}), flush=True)


if __name__ == '__main__':
    main()
