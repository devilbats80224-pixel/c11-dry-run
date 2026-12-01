"""October modeled eligibility -> primary trace, independent from production.

A compiler emits pin-checked daily JSON-lines shards. One evaluator instance sees
closed observations incrementally, even while a symbol is off roster. This
module does not initialize an engine or infer market bars, rank, or fills.
"""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from gzip import GzipFile
from hashlib import sha256
import json
import re


FIVE = 300_000
QUARTER = 900_000
DAY = 86_400_000
OCT = (1790784000000, 1793462400000)
ROSTER_SHA = "9b535dca23342f19b3e19b093e4c959e0a763bf54aaba2ba0d973e2efc41c260"
SCHEMA = "c11-oct-primary-clock-shards-v1"
WIDTHS = {"1m": 60_000, "5m": FIVE, "15m": QUARTER}
TERMINAL = {"UNAVAILABLE", "STRATEGY_VETO", "NO_SIGNAL", "SIGNAL"}


def require(condition, code, **values):
    if not condition:
        raise ValueError(json.dumps(dict(code=code, **values), sort_keys=True))


def digest(path):
    with path.open("rb") as file:
        result = sha256()
        for block in iter(lambda: file.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


@dataclass(frozen=True)
class Result:
    terminal: str
    reason: str
    callbacks: int = 0


def trace(directory, pinned_manifest, roster_path, evaluator, emit):
    """Evaluate full October. Caller must publish trace only after success."""
    return _trace(directory, pinned_manifest, roster_path, evaluator, emit,
                  OCT, ROSTER_SHA, (8928, 129814, 376, 43274))


def _trace(directory, pinned_manifest, roster_path, evaluator, emit,
           window, roster_sha, expected_counts):
    begin, stop = window
    manifest_path = directory / "manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    require(sha256(manifest_bytes).hexdigest() == pinned_manifest, "MANIFEST_HASH")
    manifest = json.loads(manifest_bytes)
    require(manifest["schema"] == SCHEMA and manifest["window"] == list(window)
            and manifest["eligible_sha256"] == roster_sha
            and manifest["basis"] == "MODELED_ELIGIBILITY_NOT_OPENMARKET_RECEIPTS",
            "MANIFEST_SCOPE")
    roster_bytes = roster_path.read_bytes()
    require(sha256(roster_bytes).hexdigest() == roster_sha, "ROSTER_HASH")
    expected = json.loads(roster_bytes)
    require(set(expected) == {str(e) for e in range(begin, stop, FIVE)}, "ROSTER_WINDOW_CLOCKS")
    market_symbols = {symbol for names in expected.values() for symbol in names}
    sources = manifest["sources"]
    require(isinstance(sources, dict) and sources and all(
        re.fullmatch(r"[a-f0-9]{64}", v) for v in sources.values()), "SOURCE_PINS")
    shards = manifest["shards"]
    require(len(shards) == (stop - begin + DAY - 1) // DAY, "SHARD_COUNT")
    n_clock = n_keys = n_due = n_callback = 0
    symbols, last = set(), {}
    totals, first_unavailable = Counter(), {}
    end = begin
    for index, shard in enumerate(shards):
        lo, hi = begin + index * DAY, min(begin + (index + 1) * DAY, stop)
        name = f"day-{index:02d}.jsonl.gz"
        require(shard["file"] == name and shard["range_ms"] == [lo, hi],
                "SHARD_DAY_ORDER", day=index)
        artifact = directory / name
        require(digest(artifact) == shard["compressed_sha256"], "SHARD_GZIP_HASH", day=index)
        content = sha256()
        with GzipFile(artifact, "rb") as stream:
            for line in stream:
                content.update(line)
                row = json.loads(line)
                require(set(row) == {"E", "observations"} and type(row["E"]) is int
                        and row["E"] == end and end < hi, "CLOCK_GAP_OR_DUPLICATE",
                        day=index, expected=end, actual=row.get("E"))
                candidates = expected[str(end)]
                require(isinstance(candidates, list) and len(candidates) == len(set(candidates)),
                        "ROSTER_DUPLICATE_OR_INVALID", E=end)
                for observation in row["observations"]:
                    _admit(observation, end, begin, sources, last, market_symbols)
                    evaluator.observe(observation)
                evaluator.advance(end)
                n_clock += 1
                for symbol in candidates:
                    symbols.add(symbol)
                    n_keys += 1
                    if end % QUARTER:
                        result = Result("NOT_DUE", "NW15_NOT_ON_15M_CLOSE")
                    else:
                        n_due += 1
                        result = evaluator.primary(symbol, end)
                        require(type(result) is Result and result.terminal in TERMINAL
                                and result.reason and result.callbacks in (0, 1)
                                and (result.terminal == "UNAVAILABLE" or result.callbacks == 1),
                                "PRIMARY_INVALID_RESULT", symbol=symbol, E=end)
                    n_callback += result.callbacks
                    totals[result.terminal] += 1
                    if result.terminal == "UNAVAILABLE":
                        first_unavailable.setdefault(result.reason, dict(E=end, symbol=symbol))
                    emit(dict(E=end, symbol=symbol, route="NW15", terminal=result.terminal,
                              reason=result.reason, actual_callbacks=result.callbacks))
                end += FIVE
        require(end == hi and content.hexdigest() == shard["decoded_sha256"],
                "SHARD_INCOMPLETE_OR_DECODED_HASH", day=index, next_expected=end)
    actual = (n_clock, n_keys, len(symbols), n_due)
    require(end == stop and actual == expected_counts, "MODELED_COVERAGE",
            expected=expected_counts, actual=actual)
    return dict(clocks=n_clock, modeled_keys=n_keys, symbols=len(symbols), due=n_due,
                actual_callbacks=n_callback, counts=dict(totals),
                missing_or_unavailable=totals["UNAVAILABLE"],
                first_unavailable_by_reason=first_unavailable,
                publisher_receipts=0, orders=0, basis=manifest["basis"])


def _admit(observation, end, begin, sources, last, market_symbols):
    # v1 observations carry raw archive OHLCV strings or raw USD-OI strings.
    require(isinstance(observation, dict) and set(observation) ==
            {"symbol", "kind", "stamp", "visible_ms", "source", "value"},
            "OBSERVATION_SHAPE")
    s, k, t, visible = (observation[x] for x in ("symbol", "kind", "stamp", "visible_ms"))
    require(isinstance(s, str) and s in market_symbols
            and observation["source"] in sources and type(t) is int and type(visible) is int,
            "OBSERVATION_PROVENANCE", symbol=s, kind=k)
    require(k in WIDTHS or k == "usd_oi", "UNKNOWN_OBSERVATION_KIND", kind=k)
    width = WIDTHS.get(k, FIVE)
    release = t if k == "usd_oi" else t + width
    require(t % width == 0 and release <= visible <= end, "FUTURE_OR_UNALIGNED_OBSERVATION",
            symbol=s, kind=k, stamp=t, visible_ms=visible, E=end)
    require(end == begin or visible > end - FIVE, "DELAYED_SHARD_OBSERVATION",
            symbol=s, kind=k, visible_ms=visible, E=end)
    value = observation["value"]
    values = [value] if k == "usd_oi" else value
    require(isinstance(values, list) and len(values) == (1 if k == "usd_oi" else 6)
            and all(isinstance(v, str) for v in values), "OBSERVATION_VALUE_SHAPE",
            symbol=s, kind=k, stamp=t)
    try:
        numbers = list(map(Decimal, values))
    except InvalidOperation:
        numbers = []
    require(numbers and all(v.is_finite() and v >= 0 for v in numbers),
            "BAD_NUMERIC_OBSERVATION", symbol=s, kind=k, stamp=t)
    if k != "usd_oi":
        o, h, l, c, _, _ = numbers
        require(0 < l <= min(o, c) <= max(o, c) <= h, "BAD_OHLC_GEOMETRY",
                symbol=s, kind=k, stamp=t)
    key = (s, k)
    require(key not in last or last[key] < t, "OBSERVATION_REWRITE_OR_DUPLICATE",
            symbol=s, kind=k, stamp=t)
    last[key] = t
