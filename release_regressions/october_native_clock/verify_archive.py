"""Read-only October source windows; machine diagnostic, not a strategy result."""
import argparse
from collections import Counter
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sys

from clock_trace import ELIGIBILITY_SHA256, candidate_trace, need, roster, summarize

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from historical_public_inputs import kline_day  # noqa: E402

ASSEMBLY_PIN = '544610a8a6a9bb8d0ac98b13eca6f7510fd5b734e5c64e4c3271406795f749bb'
EXTRA_PIN = 'c38254960be17aba44f5a3c9538168bb4717c81e24fd110d991ebf900e9da212'
DAYS = dict(first=date(2026, 9, 30))
OHLCV = ('open', 'high', 'low', 'close', 'volume')
MINUTE = 60_000


def checked(path, pin):
    data = path.read_bytes()
    need(sha256(data).hexdigest() == pin, 'SOURCE_PIN_MISMATCH', filename=path.name)
    return data


def opening_minutes(clock, native_root, extra_root, native, extra):
    """Verify 15 terminal official 1m rows for every opening-clock candidate."""
    import pyarrow as pa
    import pyarrow.feather as feather

    day = DAYS['first']
    for candidate in clock.candidates():
        s = candidate.symbol
        e = candidate.clock
        if s in native:
            origin = 'FROZEN_V3_WITH_OFFICIAL_QUOTE'
            pin = native[s]['frames']['1m']['sha256']
            normalized = native_root / 'market_v3' / s / '1m.feather'
            zip_file = native_root / 'official_october_warm_archive_v1' / f'{s}-1m-{day}.zip'
            checksum = zip_file.with_suffix('.zip.CHECKSUM')
            zip_sha = checksum.read_text().split()[0]
        else:
            origin = 'VERIFIED_OFFICIAL_ADDITIONAL_MARKET_NOT_IN_FROZEN_V3'
            entry = extra[s]
            pin = entry['price_sha256']
            normalized = extra_root / 'missing_public_delta' / s / 'ohlcv_normalized.feather'
            zip_file = normalized.parent / 'trade1m' / f'{day}.zip'
            checksum = zip_file.with_suffix('.CHECKSUM')
            zip_sha = checksum.read_text().split()[0]
            need(any(p['sha256'] == zip_sha and Path(p['path']).name == zip_file.name
                     for p in entry['delta_source_pins']), 'EXTRA_ARCHIVE_MANIFEST_MISMATCH', symbol=s)
        actual = tuple((t, *map(float, values)) for t, closed, *values in
                       kline_day(zip_file.read_bytes(), zip_sha, s, '1m', day)
                       if e - 15 * MINUTE < closed <= e)
        expected_time = tuple(range(e - 15 * MINUTE, e, MINUTE))
        need(tuple(row[0] for row in actual) == expected_time, 'FIRST_TERMINAL_CLOCK_GAP', symbol=s)
        table = feather.read_table(pa.BufferReader(checked(normalized, pin)),
                                   columns=['date', *OHLCV], use_threads=False)
        ts = table['date'].cast(pa.timestamp('ms', tz='UTC')).cast(pa.int64()).to_pylist()
        values = zip(ts, *[table[k].to_pylist() for k in OHLCV])
        normalized_rows = tuple((t, *map(float, row)) for t, *row in values if t in expected_time)
        need(tuple(row[:-1] for row in actual) == normalized_rows,
             'FIRST_TERMINAL_OHLCV_DISAGREES_WITH_PINNED_ARCHIVE', symbol=s)
        yield s, origin, zip_sha, actual, zip_file


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('frozen_archive_market_root', type=Path)
    parser.add_argument('official_extra_coverage_root', type=Path)
    args = parser.parse_args()
    base, extra = args.frozen_archive_market_root, args.official_extra_coverage_root
    clocks = roster((base / 'oi_proxy_v1/ELIGIBILITY_5M.json').read_bytes(), ELIGIBILITY_SHA256)
    src = json.loads(checked(base / 'MARKET_ASSEMBLY_V3.json', ASSEMBLY_PIN))
    assets = {r['symbol']: r for r in src['assets']}
    outside = json.loads(checked(extra / 'FULL_MONTH_REUSABLE_INPUTS.json', EXTRA_PIN))
    report = summarize(clocks, candidate_trace(clocks))
    first_outside = next((frame.end_ms, x) for frame in clocks for x in frame.symbols if x not in assets)
    first_nonascii = next((frame.end_ms, x) for frame in clocks for x in frame.symbols if not x.isascii())
    counts = Counter(s for c in clocks for s in c.symbols if not s.isascii())
    report.update(first_frozen_assembly_gap=first_outside, first_non_ascii_key=first_nonascii,
                  exact_unicode_counts=counts, first_terminal_market=[
                      dict(symbol=s, source=origin, bars=len(rows), archive_sha256=pin,
                           latest_closed_ms=clocks[0].end_ms, quote_not_synthesized=True)
                      for s, origin, pin, rows, _ in opening_minutes(clocks[0], base, extra, assets, outside)])
    print(json.dumps(report, sort_keys=True, ensure_ascii=False))


if __name__ == '__main__':
    main()
