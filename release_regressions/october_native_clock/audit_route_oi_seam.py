"""Audit Sep 29 official metrics against the frozen archive clock convention.

Never changes frozen bytes or treats an aligned projection as a native receipt.
A same-timestamp mismatch is reported, never overwritten or silently filled.
"""
import argparse
from collections import Counter
from datetime import date
from decimal import Decimal, localcontext
import json
from pathlib import Path
import sys

from build_route_oi_tape import DAY, FIVE, MARKET_SHA, OI_INDEX_SHA, checked, need

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from historical_public_inputs import oi_day  # noqa: E402

RAW_DAY = date(2026, 9, 29)
ACTIVE_THRESHOLD = Decimal('.20')


def get_ratio(series, end):
    a, b = series.get(end - FIVE - DAY), series.get(end - FIVE)
    if a is None or a <= 0 or b is None or b <= 0:
        return None
    with localcontext() as ctx:
        ctx.prec = 300
        return (b - a) / a


def left_boundary(series, end):
    first_ = end
    while True:
        value = get_ratio(series, end)
        if value is None:
            return None, [t for t in (end - FIVE - DAY, end - FIVE) if t not in series]
        if value < ACTIVE_THRESHOLD:
            return (end + FIVE if end < first_ else None), []
        end -= FIVE


def official_day(symbol, zip_file, day):
    checksum = zip_file.with_suffix('.zip.CHECKSUM').read_text().split()
    need(len(checksum) == 2 and checksum[1] == zip_file.name, 'OA_CHECKSUM_FILENAME', symbol=symbol)
    pin = checksum[0]
    source = dict(oi_day(zip_file.read_bytes(), pin, symbol, day))
    need(len(source) == 288, 'OA_WHOLE_OFFICIAL_GRID_MISSING', symbol=symbol)
    return source, pin


def compare_day(symbol, data, zip_file):
    source, pin = official_day(symbol, zip_file, RAW_DAY)
    by_delta = {}
    for delta in (-FIVE, 0, FIVE):
        matched = [source[t] == data[t + delta] for t in source if t + delta in data]
        by_delta[delta] = [sum(matched), len(matched)]
    same, offset = by_delta[0], by_delta[FIVE]
    need(offset[0] == offset[1] and offset[0] >= 20 and same[0] < offset[0],
         'OA_NO_EXACT_CLOCK_MAPPING_PROOF', symbol=symbol, comparisons=by_delta)
    # Deliberate model/time-domain conversion, not a same-key raw point or
    # an inference from price. Leave existing archived overlaps unchanged.
    aligned = dict(data)
    for t, v in source.items():
        aligned.setdefault(t + FIVE, v)
    return aligned, dict(daily_zip_sha256=pin, comparisons=by_delta)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ('tape', 'index', 'oi', 'official'):
        ap.add_argument(name, type=Path)
    ap.add_argument('--official-sep28', action='store_true')
    args = ap.parse_args()
    archive = json.loads(checked(args.tape, MARKET_SHA))
    pins = json.loads(checked(args.index, OI_INDEX_SHA))['pins']
    totals, missing, projected_gap, per_symbol = Counter(), Counter(), Counter(), {}
    still_missing = Counter()
    shift_bounds = []
    for s in sorted(archive['markets']):
        clocks = [t for t, ss in archive['clocks'] if s in ss]
        pin, = [v for n, v in pins.items() if Path(n).name == s + '.json' and Path(n).parent.name == 'oi']
        freeze = {i['timestamp']: Decimal(i['sumOpenInterestValue']) for i in
                  json.loads(checked(args.oi / (s + '.json'), pin)) if i['sumOpenInterestValue'] is not None}
        needs_repair = any(left_boundary(freeze, t)[1] for t in clocks)
        model = freeze
        if needs_repair:
            z = args.official / f'{s}-metrics-{RAW_DAY}.zip'
            model, per_symbol[s] = compare_day(s, freeze, z)
            # Only the two sources requested after the one-day audit exposed
            # their exact missing clock. No new per-symbol data cap.
            preceding = date(2026, 9, 28)
            prior_zip = args.official / f'{s}-metrics-{preceding}.zip'
            prior_is_needed = any(left_boundary(model, t)[1] for t in clocks)
            if args.official_sep28 and prior_is_needed and prior_zip.is_file():
                raw_prior, raw_pin = official_day(s, prior_zip, preceding)
                raw_recent, _ = official_day(s, z, RAW_DAY)
                need(max(raw_prior) + FIVE == min(raw_recent),
                     'OA_OFFICIAL_DAILY_SEAM_GAP', symbol=s)
                for t, v in raw_prior.items():
                    need(t + FIVE not in model or model[t + FIVE] == v,
                         'OA_ALIGNED_DAYS_CONFLICT', symbol=s)
                    model.setdefault(t + FIVE, v)
                per_symbol[s]['preceding_daily_zip_sha256'] = raw_pin
        for t in clocks:
            old_start, old_missing = left_boundary(freeze, t)
            new_start, new_missing = left_boundary(model, t)
            need(get_ratio(freeze, t) == get_ratio(model, t), 'OA_CURRENT_OI_OVERWRITTEN', symbol=s, bar_E=t)
            need(old_start is None or old_start == new_start, 'OA_KNOWN_ONSET_CHANGED', symbol=s, bar_E=t)
            totals['known_original'] += int(old_start is not None)
            totals['known_aligned_model'] += int(new_start is not None)
            totals['keys'] += 1
            totals['known_before_slice'] += int(new_start is not None and new_start < archive['range_ms'][0])
            if new_missing:
                still_missing[s] += 1
            if new_start is not None:
                shift_bounds.append(new_start)
            missing.update(old_missing)
            projected_gap.update(new_missing)
    print(json.dumps(dict(basis='DIAGNOSTIC_FROZEN_AVAILABILITY_CLOCK_ALIGNMENT_NOT_AUTHENTICATED_PUBLISHER',
                         totals=totals, original_missing_clocks=missing,
                         modeled_remaining_gaps=projected_gap, remaining_symbols=still_missing,
                         first_modeled_onset=min(shift_bounds, default=None), per_symbol=per_symbol),
                     sort_keys=True, ensure_ascii=False))


if __name__ == '__main__':
    main()
