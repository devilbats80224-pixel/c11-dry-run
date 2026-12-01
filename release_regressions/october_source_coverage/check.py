"""Read-only validation of the October source gap; never run a strategy or report a signal."""
import argparse
from collections import Counter
from hashlib import file_digest, sha256
from io import TextIOWrapper
import csv
import json
from pathlib import Path
import re
from zipfile import ZipFile

from manifest import CONTROLS, PINS, TOTALS, WINDOW

MINUTE, FIVE, QUARTER, HOUR = (60000, 300000, 900000, 3600000)


def require(condition, code):
    if not condition:
        raise ValueError('C11_OCT_' + code)


def in_root(root, name):
    p = (root / name).resolve(strict=True)
    require(p.is_relative_to(root) and p.is_file(), 'INPUT_OUTSIDE_READ_SCOPE')
    return p


def digest(p):
    with p.open('rb') as f:
        return file_digest(f, 'sha256').hexdigest()


def pinned(root, name, pin):
    p = in_root(root, name)
    require(digest(p) == pin, 'PIN_MISMATCH')
    return p


def read(root, name, pin):
    return json.loads(pinned(root, name, pin).read_bytes())


def full_groups(minutes, width, np):
    opens = minutes[minutes % width == 0]
    lengths = np.searchsorted(minutes, opens + width) - np.searchsorted(minutes, opens)
    return opens[lengths == width // MINUTE]


def history_opens(source, derived, minute_first, width, np):
    """Prefer complete minute-derived bars. Older already-closed native bars only fill prefix."""
    source = np.array(source, dtype=np.int64)
    stitched = np.r_[source[source + width <= minute_first], derived]
    require(np.all(stitched % width == 0) and np.all(np.diff(stitched) > 0), 'REPEATED_OR_UNALIGNED_BAR')
    return stitched


def key_coverage(opens, keys, width, n, np):
    """Never use the current incomplete bar, future bars, or forward fill."""
    e = np.asarray(keys, dtype=np.int64) // width * width
    return int((np.searchsorted(opens, e) - np.searchsorted(opens, e - n * width) == n).sum())


def valid_open(row, width):
    t = int(row[0])
    if t % width == 0 and int(row[6]) + 1 == t + width and all(
            0 < float(v) < float('inf') for v in row[1:5]):
        return t
    raise ValueError('C11_OCT_RAW_BAR_INVALID')


def numbered_rows(path):
    with ZipFile(path) as z:
        names = z.namelist()
        require(len(names) == 1 and re.fullmatch(r'[A-Za-z0-9_.-]+\.csv', names[0]), 'ARCHIVE_MEMBER_INVALID')
        with z.open(names[0]) as raw:
            for row in csv.reader(TextIOWrapper(raw, encoding='utf-8', newline='')):
                if row and row[0].isdigit():
                    yield row


def inspect_controls(assembly, frozen, eligibility):
    rows = read(frozen, 'c11_vectorbt_native_65_closed5_rejected_break_v1/OCT/ALL_5M_ENTRY_SOURCES.json', PINS['signals'])
    origin = 'c11_observed_partial_fee_native_0510Z_v1/OCT_IDEAL_HALF_EARLY_HALF_BOOK_CAP/'
    fills = read(frozen, origin + 'FILLS.json', PINS['fills'])
    fields = read(frozen, origin + 'FIELDS.json', PINS['fields'])
    source = read(frozen, origin + 'SOURCE_GATE.json', PINS['source_gate'])
    for label in ('first_fill', 'earliest_base_keep'):
        s, e, q, px, margin = CONTROLS[label]
        require(s in assembly and s in eligibility[str(e)], 'CONTROL_NOT_ELIGIBLE')
        match = [r for r in fields['attempts'] if (r['symbol'], r['E']) == (s, e)]
        require(len(match) == 1 and match[0]['plan']['quantity'] == q
                and match[0]['plan']['margin'] == margin, 'CONTROL_SIZING_CHANGED')
        require(sum((r['symbol'], r['entry_E'], r['qty'], r['entry']) == (s, e, q, px)
                    for r in fields['closed']) == 1, 'CONTROL_SYMBOL_FILL_LINK_CHANGED')
        require(sum(r['E'] == e and r['side'] == 'BUY' and r['qty'] == q and r['price'] == px
                    for r in fills) == 1, 'CONTROL_FILL_CHANGED')
        if label == 'first_fill':
            require(e == min(r['E'] for r in fills if r['side'] == 'BUY')
                    and any((r['symbol'], r['E'], r['state']) == (s, e, 'READY')
                            for r in source['rows']), 'CONTROL_SWEEP_MISSING')
        else:
            require(e == min(r['E'] for r in rows if r['decision'] == 'KEEP')
                    and any((r['symbol'], r['E'], r['decision']) == (s, e, 'KEEP')
                            for r in rows), 'CONTROL_PRIMARY_KEEP_MISSING')
    s, e, stale_hi, last_hi, last_c = CONTROLS['same_symbol_flat_veto']
    require(s in eligibility[str(e)] and not any(
        r['entry_E'] <= e < r['exit_time_proxy'] for r in fields['closed']
    ), 'CONTROL_VETO_CONFOUNDED_BY_HOLDING')
    require(not any((r['symbol'], r['E']) == (s, e) for r in fields['attempts']),
            'CONTROL_VETO_HAS_ATTEMPT')
    match = [r for r in rows if (r['symbol'], r['E']) == (s, e)]
    require(len(match) == 1 and match[0]['decision'] == 'VETO' and last_hi > stale_hi > last_c,
            'CONTROL_VETO_CHANGED')
    require(tuple(match[0]['known'][k] for k in (
        'old5m_high', 'latest5m_high', 'latest5m_close'
    )) == (stale_hi, last_hi, last_c), 'CONTROL_VETO_GEOMETRY_CHANGED')


def check(assembly, archive, warm5, frozen):
    import numpy as np
    import pyarrow.feather as feather

    e = read(assembly, 'oi_proxy_v1/ELIGIBILITY_5M.json', PINS['eligibility'])
    a = {r['symbol'] for r in read(assembly, 'MARKET_ASSEMBLY_V3.json', PINS['assembly'])['assets']}
    provenance = read(assembly, 'OI_EXTRA41_COVERAGE_V1.json', PINS['unscored'])
    universe = {s for x in e.values() for s in x}
    extra = universe - a
    require(provenance['status'] == 'MARKET_SOURCE_NOT_IN_335_BUNDLE_NOT_PROOF_NO_SOURCE_EXISTS'
            and extra == {r['symbol'] for r in provenance['additional']}, 'UNSCORED_SET_CHANGED')
    require(sorted(map(int, e)) == list(range(*WINDOW, FIVE)), 'CONTINUOUS_CLOCK_CHANGED')
    require(all(r['facts']['reason'] == 'CRYPTO_TAG_VERIFIED_STATIC'
                for r in provenance['additional']), 'ORIGINAL_IDENTITY_CHANGED')
    keys = {s: sorted(int(t) for t, ss in e.items() if s in ss) for s in sorted(extra)}
    require(all(len(keys[r['symbol']]) == r['oi_stats']['eligible_clocks']
                for r in provenance['additional']), 'KEY_COUNT_SOURCE_MISMATCH')
    sk = [(s, t) for s, times in keys.items() for t in times]
    counts = dict(eligible_universe=len(universe), frozen_assembly=len(a), missing_symbols=len(extra),
                  full_eligibility_keys=sum(map(len, e.values())), unscored_keys=len(sk),
                  last_unscored_E=max(t for _, t in sk))
    require(counts == TOTALS and sha256(json.dumps(sk, separators=(',', ':')).encode()).hexdigest()
            == PINS['unscored_keys'], 'KEY_COUNT_OR_IDENTITY_CHANGED')
    m = read(archive, 'FULL_MONTH_REUSABLE_INPUTS.json', PINS['minute_index'])
    w = {r['symbol']: r for r in read(archive, 'fullmonth_warmup_15m/manifest.json', PINS['warm15_index'])}
    five_index = read(warm5, 'OUTPUT_PINS.json', PINS['warm5_index'])
    require(isinstance(five_index, dict), 'WARM5_INDEX_INVALID')
    cover = Counter()
    for s, times in keys.items():
        r = m[s]
        # Read manifests' existing source references only inside approved roots.
        raw = r['delta_source_pins']
        require(len(raw) == 2, 'MINUTE_RAW_SOURCE_COUNT')
        for rec in raw:
            p = pinned(archive, rec['path'], rec['sha256'])
            require(in_root(archive, p.with_suffix('.CHECKSUM')).read_text().split()[0] ==
                    rec['sha256'], 'OFFICIAL_1M_CHECKSUM')
            cover['raw_1m_archives'] += 1
        _ = pinned(archive, r['funding']['path'], r['funding']['sha256'])
        p = pinned(archive, r['path'], r['price_sha256'])
        tab = feather.read_table(p, columns=['date', 'open', 'high', 'low', 'close', 'volume'],
                                 memory_map=True, use_threads=False)
        t = tab['date'].to_numpy().astype('datetime64[ms]').astype(np.int64)
        require(len(t) == r['row_count'] and np.all(np.diff(t) > 0)
                and np.all(t % MINUTE == 0), 'MINUTE_GRID_CHANGED')
        prices = np.column_stack([tab[k].to_numpy() for k in ('open', 'high', 'low', 'close', 'volume')])
        valid = np.isfinite(prices).all(axis=1) & (prices[:, :4] > 0).all(axis=1) & (prices[:, 4] >= 0)
        o, h, l, c, _ = prices.T
        valid &= (h >= np.maximum(o, c)) & (l <= np.minimum(o, c)) & (h >= l)
        opens = t[valid]
        for width in (MINUTE, FIVE, QUARTER, HOUR):
            cover[f'latest_verified_{width}'] += key_coverage(full_groups(opens, width, np), times, width, 1, np)
        s15 = w[s]
        arc = pinned(archive, f'fullmonth_warmup_15m/{s}-15m-2026-09.zip', s15['sha256'])
        require(s15['status'] == 'ok' and s15['sha256'] == s15['expected_sha256'] ==
                in_root(archive, arc.with_suffix('.zip.CHECKSUM')).read_text().split()[0],
                'OFFICIAL_15M_CHECKSUM')
        warm15 = [valid_open(r, QUARTER) for r in numbered_rows(arc)]
        warm_old5 = []
        for day in ('26', '27', '28', '29'):
            d = warm5 / f'official/{s}/2026-09-{day}.DELTA_ROWS.json'
            receipt = d.with_name(d.name.replace('.DELTA_ROWS.json', '.RECEIPT.json'))
            b = read(warm5, receipt, five_index[str(receipt)])
            h = b['pins'][str(d)]
            require(five_index[str(d)] == h and b['symbol'] == s, 'WARM5_RECEIPT_CHANGED')
            warm_old5.extend(valid_open(r, FIVE) for r in read(warm5, d, h))
        series15 = history_opens(warm15, full_groups(opens, QUARTER, np), t[0], QUARTER, np)
        series5 = history_opens(sorted(set(warm_old5)), full_groups(opens, FIVE, np), t[0], FIVE, np)
        cover['warm_nw15_260'] += key_coverage(series15, times, QUARTER, 260, np)
        cover['warm_rpd5_260'] += key_coverage(series5, times, FIVE, 260, np)
    require(cover.pop('raw_1m_archives') == 82 and set(cover.values()) == {len(sk)},
            'RAW_OR_CAUSAL_HISTORY_INCOMPLETE')
    inspect_controls(a, frozen, e)
    return dict(status='VERIFIED_SOURCE_COVERAGE_NO_STRATEGY_EXECUTED', counts=counts,
                coverage=cover, unscored_strategy_outcomes=len(sk), controls=sorted(CONTROLS))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    for argument in ('assembly', 'archive', 'warm5', 'frozen'):
        ap.add_argument(f'--{argument}', type=lambda p: Path(p).resolve(strict=True), required=True)
    args = ap.parse_args()
    print(json.dumps(check(args.assembly, args.archive, args.warm5, args.frozen), sort_keys=True))
