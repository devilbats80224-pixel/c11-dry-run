"""Project exact USD open-interest scalars for the pinned eight-hour route tape."""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from clock_trace import FIVE, need
from build_opening_tape import DAY, OI_INDEX_SHA
from verify_archive import checked

MARKET_SHA = '43a546003119173adca68a360ce484108ffb92de8dbaea6c841d016fe9502384'
EXCHANGE_INFO_SHA = '44dc03757edbbebbdb5441a9c750ed69f1a898b6774476c7ae025b6571b3a3ed'


def positive(v):
    return type(v) is str and Decimal(v).is_finite() and Decimal(v) > 0


def prune(raw, closes):
    points = {}
    for r in raw:
        t, v = int(r['timestamp']), r['sumOpenInterestValue']
        need(t % FIVE == 0 and t not in points, 'ROUTE_DUPLICATE_OR_OFF_CLOCK_OI')
        points[t] = v
    needed = set()
    # No guessed regime start. Any unavailable predecessor stops immediately.
    for end in closes:
        if end % FIVE:
            raise ValueError('E must be a 5m boundary')
        while end > DAY + FIVE:
            a, b = end - FIVE - DAY, end - FIVE
            for k in (a, b):
                if positive(points.get(k)):
                    needed.add(k)
            if not all(positive(points.get(k)) for k in (a, b)):
                break
            if Decimal(points[b]) * 100 < Decimal(points[a]) * 120:
                break
            end -= FIVE
    return [[t, points[t]] for t in sorted(needed)]


def build(market, index_path, exchange, oi_root):
    cut = json.loads(checked(market, MARKET_SHA))
    points_index = json.loads(checked(index_path, OI_INDEX_SHA))['pins']
    listing = {x['symbol']: x.get('onboardDate') for x in json.loads(
        checked(exchange, EXCHANGE_INFO_SHA))['data']['symbols']
        if x['quoteAsset'] == 'USDT' and x['contractType'] == 'PERPETUAL'}
    out = {}
    for s in sorted(cut['markets']):
        needs = [t for t, names in cut['clocks'] if s in names]
        p, = [v for k, v in points_index.items() if Path(k).name == s + '.json' and Path(k).parent.name == 'oi']
        oi = prune(json.loads(checked(oi_root / (s + '.json'), p)), needs)
        start = listing.get(s)
        need(type(start) is int and 0 < start <= cut['range_ms'][0], 'ROUTE_NATIVE_LISTING_UNAVAILABLE', symbol=s)
        out[s] = dict(listing_ms=start, oi=oi, oi_archive_sha256=p)
    return dict(schema='c11-oct-8h-route-oi-v1', basis=(
        'frozen USD OI; archive end T observed in model at T+5m, not a native HTTP receipt'),
        market_sha256=MARKET_SHA, metadata_sha256=EXCHANGE_INFO_SHA,
        oi_index_sha256=OI_INDEX_SHA, markets=out)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('market', 'index', 'exchange', 'oi', 'output'):
        p.add_argument(arg, type=Path)
    args = p.parse_args()
    b = (json.dumps(build(args.market, args.index, args.exchange, args.oi),
                    separators=(',', ':'), sort_keys=True) + '\n').encode()
    with args.output.open('xb') as f:
        f.write(b)
    print(sha256(b).hexdigest(), len(b))


if __name__ == '__main__':
    main()
