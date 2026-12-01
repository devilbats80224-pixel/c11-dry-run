"""Prepare a continuous read-only October source tape, not decision or order outcomes."""
import argparse
from collections import defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from build_opening_tape import (DAY, OI_INDEX_SHA, QUARTER, WARM15_PIN, WARM5_PIN,
                                compressed_rows, frozen_rows, grid, market_bar)
from clock_trace import ELIGIBILITY_SHA256, FIVE, LO, need, roster
from verify_archive import ASSEMBLY_PIN, EXTRA_PIN, MINUTE, OHLCV, checked, kline_day

STOP = LO + 8 * 3_600_000  # first UTC source day, Taipei Oct 1 08:00 excluded
FIRST_DAY = date(2026, 9, 30)
ROSTER_SOURCE = 'BINANCE_USD_OI_MODEL_NOT_ORIGINAL_OPENMARKET_PAGE'


def own_day(base, extra, s, entry, supplement):
    import pyarrow as pa
    import pyarrow.feather as feather

    if entry is not None:
        origin = 'FROZEN_V3_AND_OFFICIAL_MINUTE'
        original = base / 'market_v3' / s / '1m.feather'
        pin = entry['frames']['1m']['sha256']
        arc = base / 'official_october_warm_archive_v1' / f'{s}-1m-{FIRST_DAY}.zip'
        zipped_pin = arc.with_suffix('.zip.CHECKSUM').read_text().split()[0]
    else:
        origin = 'SUPPLEMENTAL_PUBLIC_MARKET_NOT_IN_FROZEN_V3'
        original = extra / 'missing_public_delta' / s / 'ohlcv_normalized.feather'
        pin = supplement['price_sha256']
        arc = original.parent / 'trade1m' / f'{FIRST_DAY}.zip'
        zipped_pin = arc.with_suffix('.CHECKSUM').read_text().split()[0]
        need(any(r['sha256'] == zipped_pin and Path(r['path']).name == arc.name
                 for r in supplement['delta_source_pins']), 'CONTIGUOUS_EXTRA_MINUTE_PIN', symbol=s)
    raw = tuple(kline_day(arc.read_bytes(), zipped_pin, s, '1m', FIRST_DAY))
    relevant = tuple(market_bar(r) for r in raw if LO - QUARTER < r[1] < STOP)
    tbl = feather.read_table(pa.BufferReader(checked(original, pin)), memory_map=False,
                             use_threads=False, columns=['date', *OHLCV])
    times = tbl['date'].cast(pa.timestamp('ms', tz='UTC')).cast(pa.int64()).to_pylist()
    comparison = tuple((t, *map(float, x))
                       for t, *x in zip(times, *[tbl[k].to_pylist() for k in OHLCV])
                       if LO - QUARTER <= t < STOP - MINUTE)
    need(tuple(row[:-1] for row in relevant) == comparison, 'CONTIGUOUS_ORIGINAL_OFFICIAL_OHLCV_DIFF', symbol=s)
    return raw, relevant, dict(origin=origin, minute_zip=zipped_pin, normalized_minute=pin)


def extra_warm(s, extra, warm, cache, raw, five_index, quarter_index):
    archive15 = extra / 'fullmonth_warmup_15m' / f'{s}-15m-2026-09.zip'
    p15 = quarter_index[s]
    pin15 = p15['sha256']
    need(p15['status'] == 'ok' and pin15 == p15['expected_sha256']
         == archive15.with_suffix('.zip.CHECKSUM').read_text().split()[0],
         'CONTIGUOUS_EXTRA_QUARTER_PIN', symbol=s)
    q = tuple(compressed_rows(archive15, pin15, archive15.stem + '.csv', QUARTER, end=LO))
    f, pins = [], {}
    day = date(2026, 9, 29)
    loc = warm / 'official' / s / f'{day}.zip'
    record = loc.with_suffix('.RECEIPT.json')
    rp, = [v for name, v in five_index.items() if name.endswith(f'/official/{s}/{record.name}')]
    receipt = json.loads(checked(record, rp))
    zn = f'{s}-5m-{day}.zip'
    zp, = [v for name, v in receipt['pins'].items() if Path(name).name in (loc.name, zn)]
    need(receipt['symbol'] == s and receipt['UTC_date'] == str(day)
         and zp == loc.with_suffix('.CHECKSUM').read_text().split()[0],
         'CONTIGUOUS_EXTRA_FIVE_PIN', symbol=s)
    src = loc if loc.is_file() else cache / s / zn
    pins['early_five_official_sha256'] = zp
    if src.is_file():
        f.extend(market_bar(r) for r in kline_day(src.read_bytes(), zp, s, '5m', day))
    else:
        fallback = loc.with_suffix('.DELTA_ROWS.json')
        dp, = [v for name, v in receipt['pins'].items() if Path(name).name == fallback.name]
        need(receipt['source'] == 'EXACT_LOCAL_CACHE_REUSE' and any(
            name.endswith(f'/official/{s}/{fallback.name}') and v == dp for name, v in five_index.items()),
            'CONTIGUOUS_EXTRA_FIVE_FALLBACK_PIN', symbol=s)
        for r in json.loads(checked(fallback, dp)):
            t = int(r[0])
            need(t % FIVE == 0 and int(r[6]) + 1 == t + FIVE, 'CONTIGUOUS_EXTRA_FIVE_CLOCK', symbol=s)
            f.append((t, *(float(r[i]) for i in (1, 2, 3, 4, 5, 7))))
        pins['early_five_archived_delta_sha256'] = dp
    raw_dict = {r[0]: r for r in raw if r[1] <= LO}
    for t in sorted(raw_dict):
        if t % FIVE or t + FIVE > LO:
            continue
        opens = tuple(range(t, t + FIVE, MINUTE))
        if not all(i in raw_dict for i in opens):
            continue
        b = tuple(raw_dict[i] for i in opens)
        f.append((t, float(b[0][2]), float(max(r[3] for r in b)), float(min(r[4] for r in b)),
                  float(b[-1][5]), float(sum(r[6] for r in b)), float(sum(r[7] for r in b))))
    return tuple(f), q, dict(early_quarter_official_sha256=pin15, **pins)


def oi_points(oi, pins, symbol, times):
    p, = [v for name, v in pins.items() if Path(name).name == symbol + '.json'
          and Path(name).parent.name == 'oi']
    keyset = {d for t in times for d in (t - FIVE, t - FIVE - DAY)}
    out = {}
    for r in json.loads(checked(oi / (symbol + '.json'), p)):
        stamp = int(r['timestamp'])
        if stamp not in keyset:
            continue
        need(stamp not in out, 'CONTIGUOUS_OI_DUPLICATE_CLOCK', symbol=symbol, clock=stamp)
        v = r['sumOpenInterestValue']
        val = Decimal(v)
        if val.is_finite() and val >= 0:
            out[stamp] = v
    return sorted(out.items()), p


def build(base, extra, warm, cache, oi):
    all_clocks = roster((base / 'oi_proxy_v1/ELIGIBILITY_5M.json').read_bytes(), ELIGIBILITY_SHA256)
    clocks = tuple(c for c in all_clocks if LO <= c.end_ms < STOP)
    members = defaultdict(list)
    for c in clocks:
        for s in c.symbols:
            members[s].append(c.end_ms)
    original = {x['symbol']: x for x in json.loads(checked(base / 'MARKET_ASSEMBLY_V3.json', ASSEMBLY_PIN))['assets']}
    fallback = json.loads(checked(extra / 'FULL_MONTH_REUSABLE_INPUTS.json', EXTRA_PIN))
    five_index = json.loads(checked(warm / 'OUTPUT_PINS.json', WARM5_PIN))
    q_index = {x['symbol']: x for x in json.loads(checked(
        extra / 'fullmonth_warmup_15m/manifest.json', WARM15_PIN))}
    oi_index = json.loads(checked(base / 'oi_proxy_v1/DONE.json', OI_INDEX_SHA))['pins']
    records = {}
    for s, times in sorted(members.items()):
        raw, minutes, scope = own_day(base, extra, s, original.get(s), fallback.get(s))
        if s in original:
            f, fp = frozen_rows(base, original[s], '5m')
            q, qp = frozen_rows(base, original[s], '15m')
            pins = dict(early_frozen_five_sha256=fp, early_frozen_quarter_sha256=qp)
        else:
            f, q, pins = extra_warm(s, extra, warm, cache, raw, five_index, q_index)
        points, p = oi_points(oi, oi_index, s, times)
        records[s] = dict(minute=minutes, five=grid(f, FIVE, 400, LO),
                          quarter=grid(q, QUARTER, 260, LO), oi=points, source=scope,
                          pins=dict(modeled_oi_sha256=p, **pins))
    return dict(schema='c11-oct-contiguous-input-v1', range_ms=[LO, STOP],
                availability='CLOSED_ARCHIVE_MINUTES_NOT_ORIGINAL_NETWORK_RECEIPTS',
                origin=ROSTER_SOURCE, roster_pin=ELIGIBILITY_SHA256,
                clocks=[[c.end_ms, list(c.symbols)] for c in clocks], markets=records)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('frozen', 'extra', 'warm', 'cache', 'oi', 'output'):
        p.add_argument(name, type=Path)
    a = p.parse_args()
    raw = (json.dumps(build(a.frozen, a.extra, a.warm, a.cache, a.oi), ensure_ascii=False,
                      sort_keys=True, separators=(',', ':')) + '\n').encode()
    with a.output.open('xb') as f:
        f.write(raw)
    print(sha256(raw).hexdigest(), len(raw))


if __name__ == '__main__':
    main()
