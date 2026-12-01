"""Offline October lineage diagnostic; archived candle clocks are not wire receipts."""
from gzip import decompress
from hashlib import sha256
import json
from pathlib import Path
import sys
from threading import Event
from types import SimpleNamespace as N

from auto_cold_archive import Hold, retained_minute_prefix
from atr_er_checkpoint import AtrErCheckpoint
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from closed_minute_basis import project_closed_minutes
from cold_prefix import ColdPrefixAdmission

PREFIX_GZIP = 'a31c3c803a98a81d7442b9671a703bad12fe78d5871193b3bd24151d6e72e168'
PREFIX_JSON = '986c760bc280e555470196ffff3a9cff13b257a4026cf37c1c4a3bff8b807d74'
CARRY_GZIP = '9f75ba11cb58b5ce41121856b02799c68f63011bb757db4085daebab322c1f20'
CARRY_JSON = '43a546003119173adca68a360ce484108ffb92de8dbaea6c841d016fe9502384'


def require(condition, symbol, stage, expected, actual):
    if not condition:
        raise AssertionError(f'C11_OCT_RETAINED {symbol} {stage}: expected={expected}, actual={actual}')


def read(path, gzip_pin, decoded_pin):
    payload = Path(path).read_bytes()
    require(sha256(payload).hexdigest() == gzip_pin, 'FIXTURE', 'gzip', gzip_pin, sha256(payload).hexdigest())
    decoded = decompress(payload)
    require(sha256(decoded).hexdigest() == decoded_pin, 'FIXTURE', 'json', decoded_pin, sha256(decoded).hexdigest())
    return json.loads(decoded)


def opens(rows):
    return tuple(row.open_ms for row in (rows or ()))


def bars(rows):
    # Simulate availability at the historical close only. The fixture gives
    # no original publisher generation, rank, wire clock or strategy result.
    return tuple(ClosedBar(r[0], r[0] + MINUTE, *map(float, r[1:])) for r in rows)


def verify_market(symbol, market, raw_carry, start_window, stop):
    origin, cutoff = market['retained_prefix_ms']
    episode = market['episode_first_ms']
    opening = cutoff + QUARTER
    listing, attach = market['listing_ms'], market['attach_market_tape_ms']
    prefix = bars(market['selected_1m'])
    carry = bars(raw_carry['minute'])
    require(listing < origin and 0 <= episode - opening < QUARTER and origin % QUARTER == 0,
            symbol, 'segment clocks', 'listing < origin; aligned cutoff precedes episode quarter', (listing, origin, cutoff, opening))
    require(opens(prefix) == tuple(range(origin, attach, MINUTE)) and
            opens(carry) == tuple(range(attach, stop - MINUTE, MINUTE)),
            symbol, 'archive/tape join', 'contiguous to one minute before stop', (len(prefix), len(carry)))
    require(all(r.valid(MINUTE) for r in prefix + carry), symbol, 'canonical bars', 'valid 1m rows', False)

    store = CausalBars(':memory:')
    AtrErCheckpoint(store)
    try:
        # Projected timestamps are still enforced when even future rows
        # already exist in the offline fixture DB (adversarial visibility).
        store.record(symbol, MINUTE, prefix + carry)
        same_fact = N(symbol=symbol, pair=symbol[:-4] + '/USDT:USDT', origin=listing, boundary=opening)
        exact = store.range(symbol, MINUTE, origin, cutoff, cutoff)
        require(len(exact) == 6015, symbol, 'seed minutes', 6015, len(exact))
        require(not store.range(symbol, MINUTE, origin, cutoff, cutoff - 1),
                symbol, 'before source closed', 'not visible', 'premature full prefix')
        require(not store.range(symbol, MINUTE, opening - MINUTE, opening, opening - 1),
                symbol, 'future terminal minute', 'not visible', 'future terminal minute visible')
        try:
            retained_minute_prefix(same_fact, exact[:-1], opening, opening + MINUTE, origin, Event())
        except Hold as exc:
            require(exc.status == 'AUTO_ARCHIVE_CONTINUITY_GAP', symbol, 'incomplete seed refusal',
                    'AUTO_ARCHIVE_CONTINUITY_GAP', exc.status)
        else:
            require(False, symbol, 'incomplete seed refusal', 'refuse', 'accepted')
        require(store.contract_segment(symbol, listing, opening) is None,
                symbol, 'before bootstrap', 'no segment', 'unexpected existing segment')
        source, prepared = retained_minute_prefix(same_fact, exact, opening, opening + MINUTE, origin, Event())
        current = [False]
        owner = N(store=store, phase_allows=lambda: True, tap=N(current=lambda f: f is same_fact and current[0]),
                  check_store=lambda: None)
        lane = ColdPrefixAdmission({symbol: source}, lambda: opening)
        try:
            require(not lane.install(owner, same_fact, prepared) and store.segment(symbol) is None,
                    symbol, 'before authority', 'no install', 'state installed')
            current[0] = True
            require(lane.install(owner, same_fact, prepared), symbol, 'lineage install', 'accepted', 'refused')
        finally:
            lane.close()
        bound = store.contract_segment(symbol, listing, opening)
        require(bound is not None and bound.open_ms == origin and bound.proven_at_ms == opening,
                symbol, 'retained lineage', (origin, opening), bound)
        require(store.contract_segment(symbol, listing, opening - 1) is None and
                store.contract_segment(symbol, listing + FIVE, opening) is None,
                symbol, 'negative lineage', 'no future or mismatched listing', 'untrusted lineage accepted')
        state = store.rpd_progress(symbol, cutoff, opening)
        require(state is not None and state.next_open == cutoff and state.closed().known,
                symbol, 'installed RPD', f'known at {cutoff}', None if state is None else state.next_open)

        last_known = stop - FIVE
        window_clocks = set()
        for end in range(cutoff + FIVE, last_known + FIVE, FIVE):
            start = end - FIVE
            future = project_closed_minutes(store, symbol, FIVE, start, end, end - 1)
            require(not future, symbol, '5m before close', 'not visible', len(future or ()))
            live = project_closed_minutes(store, symbol, FIVE, start, end, end)
            require(opens(live) == (start,), symbol, '5m carry', start, opens(live))
            store.record(symbol, FIVE, live)
            if end < opening:
                require(store.rpd_progress(symbol, end, end) is None, symbol,
                        'RPD before lineage available', 'not visible', 'premature state')
                continue
            tick = store.rpd_progress(symbol, end, end)
            require(tick is not None and tick.origin == origin and tick.n == (end - origin) // FIVE
                    and tick.next_open == end and tick.observed <= end and tick.closed().known,
                    symbol, 'RPD carry', f'known at {end}', None if tick is None else tick.next_open)
            if start_window <= end < stop:
                window_clocks.add(end)
        require(window_clocks == set(range(start_window, stop, FIVE)), symbol, 'required clock scope',
                '96 clocks, start inclusive and stop exclusive', len(window_clocks))
        require(not project_closed_minutes(store, symbol, FIVE, last_known, stop, stop),
                symbol, 'last 5m', 'unavailable: terminal 1m absent', 'complete')
        tail = store.rpd_progress(symbol, stop, stop)
        require(tail is not None and tail.next_open == last_known and store.rpd_sample(symbol, stop, stop) is None,
                symbol, 'exclusive stop (outside window)', f'no verdict; RPD cursor stays {last_known}',
                None if tail is None else tail.next_open)
        return len(window_clocks), (last_known - opening) // FIVE + 1
    finally:
        store.db.close()


def main(prefix_path, carry_path):
    prefix, carry = read(prefix_path, PREFIX_GZIP, PREFIX_JSON), read(carry_path, CARRY_GZIP, CARRY_JSON)
    require(prefix['schema'] == 'c11-october-retained-minute-input-v1' and
            prefix['source'] == 'OFFICIAL_HISTORICAL_CLOSED_CANDLES_NOT_PUBLISHER_OR_NETWORK_RECEIPTS' and
            carry['schema'] == 'c11-oct-contiguous-input-v1' and
            carry['availability'] == 'CLOSED_ARCHIVE_MINUTES_NOT_ORIGINAL_NETWORK_RECEIPTS' and
            prefix['market_8h_sha256'] == CARRY_JSON,
            'FIXTURE', 'schemas and lineage', 'pinned public historical inputs', 'source mismatch')
    markets = prefix['markets']
    start, stop = carry['range_ms']
    require(stop - start == 96 * FIVE and [row[0] for row in carry['clocks']] == list(range(start, stop, FIVE)),
            'FIXTURE', 'required clocks', '96 clocks with exclusive stop', len(carry['clocks']))
    require(len(markets) == 14 and set(markets) <= set(carry['markets']),
            'FIXTURE', 'market coverage', 14, len(markets))
    counts = [verify_market(symbol, market, carry['markets'][symbol], start, stop)
              for symbol, market in sorted(markets.items())]
    print(f'C11_OCT_RETAINED_DIAGNOSTIC markets=14 exact_seed_1m_per_market=6015 '
          f'known_five_rpd_window={sum(row[0] for row in counts)} '
          f'known_five_rpd_including_prewindow={sum(row[1] for row in counts)} '
          f'last_required={stop - FIVE} stop_exclusive={stop} basis=closed_archive_only')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('usage: test_october_retained_prefix.py RETAINED_PREFIX_JSON_GZ CONTIGUOUS_8H_JSON_GZ')
    main(*sys.argv[1:])
