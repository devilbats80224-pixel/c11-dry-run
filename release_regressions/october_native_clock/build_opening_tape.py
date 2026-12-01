"""Build the bounded publicly sourced October opening NW15 callback tape.

Each archive row and exact independent identity are checked before projection.
The output is inputs/provenance, not expected decisions or a captured publication.
"""
import argparse
import csv
from datetime import date
from decimal import Decimal, localcontext
from hashlib import sha256
from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
from zipfile import ZipFile

from clock_trace import ELIGIBILITY_SHA256, FIVE, LO, need, roster
from verify_archive import ASSEMBLY_PIN, EXTRA_PIN, MINUTE, OHLCV, checked, kline_day, opening_minutes

OI_INDEX_SHA = 'f7dd6f30e3ef44511526ca1ddcb5731d38b9ee7d702ac1040b316f0554a532a8'
WARM15_PIN = '0dde0a159dac6ccfc334f6828742020eabeb82311be589a0e14e4d52cdfa5db5'
WARM5_PIN = 'd2b55741d26770573ecd1338728c268cb3d1f65c88698203cd17847181d6f963'
QUARTER = 3 * FIVE
DAY = 288 * FIVE


def market_bar(row):
    opened, _closed, *values = row
    return (opened, *map(float, values))


def grid(rows, width, n, end):
    subset = tuple(r for r in rows if end - width * n <= r[0] < end)
    return subset if tuple(r[0] for r in subset) == tuple(range(end - width * n, end, width)) else ()


def frozen_rows(root, entry, tf):
    import pyarrow as pa
    import pyarrow.feather as feather
    loc = root / 'market_v3' / entry['symbol'] / (tf + '.feather')
    pin = entry['frames'][tf]['sha256']
    table = feather.read_table(pa.BufferReader(checked(loc, pin)), columns=['date', *OHLCV, 'quote_volume'],
                               use_threads=False)
    times = table['date'].cast(pa.timestamp('ms', tz='UTC')).cast(pa.int64()).to_pylist()
    return tuple((t, *map(float, row)) for t, *row in
                 zip(times, *[table[k].to_pylist() for k in (*OHLCV, 'quote_volume')])
                 if LO - (400 * FIVE if tf == '5m' else 260 * QUARTER) <= t < LO
                 and all(x is not None for x in row)), pin


def compressed_rows(file, pin, member, width, *, end):
    with ZipFile(BytesIO(checked(file, pin))) as z:
        need(z.namelist() == [member], 'ARCHIVE_MEMBER_MISMATCH', filename=file.name)
        with z.open(member) as raw:
            for row in csv.reader(TextIOWrapper(raw, encoding='utf-8', newline='')):
                if not row or not row[0].isdigit():
                    continue
                t = int(row[0])
                need(int(row[6]) + 1 == t + width and t % width == 0,
                     'NATIVE_PRE_ROLL_CLOCK', filename=file.name)
                if t + width <= end:
                    yield (t, *(float(row[i]) for i in (1, 2, 3, 4, 5, 7)))


def merged_oi(oi_root, info, symbol, clock):
    source = [pin for name, pin in info['pins'].items()
              if Path(name).name == symbol + '.json' and Path(name).parent.name == 'oi']
    need(len(source) == 1, 'OI_DAY_PIN_MISSING', symbol=symbol)
    as_of = clock - FIVE
    want = set((as_of - DAY, as_of))
    vals = sorted((int(r['timestamp']), r['sumOpenInterestValue']) for r in
                  json.loads(checked(oi_root / (symbol + '.json'), source[0]))
                  if int(r['timestamp']) in want)
    need({v[0] for v in vals} == want and len(vals) == 2, 'OI_DAY_EXACT_POINTS_MISSING', symbol=symbol)
    earlier, current = (Decimal(v) for _, v in vals)
    with localcontext() as ctx:
        ctx.prec = 80
        need(earlier.is_finite() and earlier > 0 and current.is_finite() and current * 100 >= earlier * 120,
             'FIRST_MODELED_OI_NOT_ELIGIBLE', symbol=symbol)
    return vals, source[0]


def build(base, extra, warm, cache, oi_root):
    clocks = roster((base / 'oi_proxy_v1/ELIGIBILITY_5M.json').read_bytes(), ELIGIBILITY_SHA256)
    assets = {r['symbol']: r for r in json.loads(checked(base / 'MARKET_ASSEMBLY_V3.json', ASSEMBLY_PIN))['assets']}
    outside = json.loads(checked(extra / 'FULL_MONTH_REUSABLE_INPUTS.json', EXTRA_PIN))
    info = json.loads(checked(base / 'oi_proxy_v1/DONE.json', OI_INDEX_SHA))
    pins5 = json.loads(checked(warm / 'OUTPUT_PINS.json', WARM5_PIN))
    archive15 = extra / 'fullmonth_warmup_15m'
    pins15 = {r['symbol']: r for r in json.loads(checked(archive15 / 'manifest.json', WARM15_PIN))}
    tape = dict(schema='c11-oct-open-primary-input-v1', close_ms=LO,
                source='MODELED_BINANCE_USD_OI_NOT_HISTORICAL_OPENMARKET', cases={})
    for s, origin, pin1, terminal, dayfile in opening_minutes(clocks[0], base, extra, assets, outside):
        oivals, oipin = merged_oi(oi_root, info, s, LO)
        pins = dict(official_minute_sha256=pin1, prior_usd_oi_sha256=oipin)
        if s in assets:
            five, pins['frozen_five_sha256'] = frozen_rows(base, assets[s], '5m')
            quarter, pins['frozen_quarter_sha256'] = frozen_rows(base, assets[s], '15m')
        else:
            arc15 = archive15 / f'{s}-15m-2026-09.zip'
            pin15 = pins15[s]['sha256']
            need(pin15 == pins15[s]['expected_sha256'] ==
                 arc15.with_suffix('.zip.CHECKSUM').read_text().split()[0]
                 and pins15[s]['status'] == 'ok', 'EXTRA_FIFTEEN_SOURCE_PIN', symbol=s)
            quarter = tuple(compressed_rows(arc15, pin15, arc15.stem + '.csv', QUARTER, end=LO))
            pins['official_quarter_sha256'] = pin15
            five = []
            daily_pins = {}
            for day in ('28', '29'):
                dt = date(2026, 9, int(day))
                loc = warm / 'official' / s / f'{dt}.zip'
                receipt = loc.with_suffix('.RECEIPT.json')
                iraw, = [p for n, p in pins5.items() if n.endswith(f'/official/{s}/{receipt.name}')]
                record = json.loads(checked(receipt, iraw))
                own_cache_name = f'{s}-5m-{dt}.zip'
                fpin, = [v for p, v in record['pins'].items() if Path(p).name in
                         (loc.name, own_cache_name)]
                source = loc if loc.is_file() else cache / s / own_cache_name
                need(fpin == loc.with_suffix('.CHECKSUM').read_text().split()[0] and record['symbol'] == s,
                     'EXTRA_FIVE_SOURCE_PIN', symbol=s)
                if source.is_file():
                    five.extend(market_bar(r) for r in kline_day(source.read_bytes(), fpin, s, '5m', dt))
                    daily_pins[dt.isoformat()] = dict(official_zip_sha256=fpin, rehashed_here=True)
                else:
                    delta = loc.with_suffix('.DELTA_ROWS.json')
                    rpin, = [v for p, v in record['pins'].items() if Path(p).name == delta.name]
                    need(record['source'] == 'EXACT_LOCAL_CACHE_REUSE'
                         and any(p.endswith(f'/official/{s}/{delta.name}') and h == rpin
                                 for p, h in pins5.items()), 'EXTRA_DELTA_SOURCE_MISMATCH', symbol=s)
                    for rr in json.loads(checked(delta, rpin)):
                        t = int(rr[0])
                        need(t % FIVE == 0 and int(rr[6]) + 1 == t + FIVE,
                             'EXTRA_DELTA_CLOCK', symbol=s)
                        five.append((t, *(float(rr[i]) for i in (1, 2, 3, 4, 5, 7))))
                    daily_pins[dt.isoformat()] = dict(official_zip_sha256=fpin, rehashed_here=False,
                                                    archived_delta_sha256=rpin)
            last_day = date(2026, 9, 30)
            minutes = [r for r in kline_day(dayfile.read_bytes(), pin1, s, '1m', last_day) if r[1] <= LO]
            for i in range(0, len(minutes), 5):
                chunk = minutes[i:i + 5]
                if len(chunk) != 5 or chunk[0][0] % FIVE or chunk[-1][1] != chunk[0][0] + FIVE:
                    continue
                t = chunk[0][0]
                five.append((t, float(chunk[0][2]), float(max(r[3] for r in chunk)),
                             float(min(r[4] for r in chunk)), float(chunk[-1][5]),
                             float(sum(r[6] for r in chunk)), float(sum(r[7] for r in chunk))))
            pins['official_early_five_sha256'] = daily_pins
        f400, q260 = grid(five, FIVE, 400, LO), grid(quarter, QUARTER, 260, LO)
        short = grid(five, FIVE, 260, LO)
        case = dict(origin=origin, source_pins=pins, minute=terminal, oi=oivals)
        if not short or not q260:
            case['readiness'] = 'OPENING_PRE_ROLL_MISSING'
            case['available'] = [len(short), len(q260)]
        else:
            case['readiness'] = 'ROLLING_HISTORY_PRESENT_NOT_LIVE_RPD_CHECKPOINT'
            case.update(five=f400 or short, quarter=q260)
        tape['cases'][s] = case
    return tape


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('frozen', 'extra', 'warm', 'cache', 'oi', 'output'):
        parser.add_argument(key, type=Path)
    p = parser.parse_args()
    raw = (json.dumps(build(p.frozen, p.extra, p.warm, p.cache, p.oi), separators=(',', ':'), ensure_ascii=False,
                      sort_keys=True) + '\n').encode()
    with p.output.open('xb') as f:
        f.write(raw)
    print(sha256(raw).hexdigest(), len(raw))


if __name__ == '__main__':
    main()
