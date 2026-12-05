"""Prepare first-day and bounded prewarm official archives on the hosted runner."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import run
import sys

from historical_public_inputs import DAY, FIVE, kline_day, oi_day
from datetime import date, timedelta

SYMBOLS = ('AKEUSDT', 'GWEIUSDT', 'LAUSDT', 'POWRUSDT', 'QUSDT', 'REDUSDT', 'RSRUSDT')
DAYS = ('2026-10-30', '2026-10-31', '2026-11-01')
GWEI_WARM = tuple((date(2026, 10, 2) + timedelta(days=i)).isoformat() for i in range(28))
GWEI_OI = tuple(date(2026, 10, i).isoformat() for i in range(25, 30))
SOURCE = 'https://data.binance.vision/data/futures/um/daily'


def download(root, symbol, day, channel):
    name = f'{symbol}-{channel}-{day}.zip'
    suffix = f'metrics/{symbol}' if channel == 'metrics' else f'klines/{symbol}/{channel}'
    path = root / name
    for ext in ('', '.CHECKSUM'):
        run(['curl', '-fsSL', '--retry', '2', '--max-time', '30',
             '-o', str(path) + ext, f'{SOURCE}/{suffix}/{name}{ext}'], check=True)
    verify(root, symbol, day, channel)


def verify(root, symbol, day, channel):
    name = f'{symbol}-{channel}-{day}.zip'
    path = root / name
    pin, announced = Path(str(path) + '.CHECKSUM').read_text().split()
    if announced.lstrip('*') != name or len(pin) != 64:
        raise ValueError(f'C11_NOV01_ARCHIVE_CHECKSUM_FORMAT {name}')
    raw = path.read_bytes()
    stamp = date.fromisoformat(day)
    if channel == 'metrics':
        ticks = list(oi_day(raw, pin, symbol, stamp))
        expected = DAY // FIVE
    else:
        ticks = list(kline_day(raw, pin, symbol, channel, stamp))
        expected = DAY // {'1m': 60_000, '5m': FIVE, '15m': 900_000, '1h': 3_600_000}[channel]
    if len(ticks) != expected:
        raise ValueError(f'C11_NOV01_ARCHIVE_INCOMPLETE {name} {len(ticks)} {expected}')
    print(f'C11_NOV01_ARCHIVE_VERIFIED {name} {pin} rows={len(ticks)}', flush=True)


def main():
    root = Path(sys.argv[1])
    if len(sys.argv) == 3 and sys.argv[2] == '--verify-only':
        files = sorted(root.glob('*.zip'))
        if not files:
            raise ValueError('C11_NOV01_ARCHIVE_INVENTORY_EMPTY')
        with ThreadPoolExecutor(max_workers=8) as workers:
            def verify_file(file):
                symbol, channel, day = file.stem.split('-', 2)
                verify(root, symbol, day, channel)
            list(workers.map(verify_file, files))
        return
    root.mkdir(mode=0o755)
    with ThreadPoolExecutor(max_workers=8) as workers:
        pending = [workers.submit(download, root, symbol, day, channel)
                   for symbol in SYMBOLS for day in DAYS for channel in ('1m', 'metrics')]
        pending += [workers.submit(download, root, 'GWEIUSDT', day, '1m') for day in GWEI_WARM]
        pending += [workers.submit(download, root, 'GWEIUSDT', day, 'metrics') for day in GWEI_OI]
        pending += [workers.submit(download, root, 'QUSDT', day, '1m') for day in GWEI_WARM]
        pending += [workers.submit(download, root, 'QUSDT', day, channel)
                    for day in DAYS[1:] for channel in ('5m', '15m', '1h')]
        pending += [workers.submit(download, root, 'RSRUSDT', day, '1m') for day in GWEI_WARM]
        pending += [workers.submit(download, root, 'RSRUSDT', day, channel)
                    for day in DAYS[1:] for channel in ('5m', '15m', '1h')]
        pending += [workers.submit(download, root, 'REDUSDT', day, '1m') for day in GWEI_WARM]
        pending += [workers.submit(download, root, 'REDUSDT', day, channel) for day in DAYS[1:]
                    for channel in ('5m','15m','1h')]
        pending += [workers.submit(download, root, 'POWRUSDT', day, '1m') for day in ('2026-10-28','2026-10-29')]
        pending += [workers.submit(download, root, 'POWRUSDT', '2026-11-01', channel) for channel in ('5m','1h')]
        pending += [workers.submit(download, root, 'LAUSDT', day, '1m') for day in ('2026-10-28','2026-10-29')]
        pending += [workers.submit(download, root, 'LAUSDT', '2026-11-01', channel) for channel in ('5m','1h')]
        for f in pending:
            f.result()


if __name__ == '__main__':
    main()
