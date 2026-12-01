"""Continuous October archive roster and separately sourced native callback trace.

The archive describes eligibility, not a capture of the original publisher. This
module never makes a bridge lease, creates an order, or feeds expected answers to
the candidate. Positive/negative evidence must come from a supplied real adapter.
"""
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass
from hashlib import sha256
from typing import Literal
import json
import re

FIVE = 300_000
LO, HI = 1790784000000, 1793462400000
ELIGIBILITY_SHA256 = '9b535dca23342f19b3e19b093e4c959e0a763bf54aaba2ba0d973e2efc41c260'
ARCHIVE_SCOPE = 'BINANCE_USD_OI_MODELED_ELIGIBILITY_NOT_OPENMARKET_PUBLICATION'
MISSING_PUBLISHER = 'UNKNOWN_NO_AUTHENTICATED_HISTORICAL_PUBLISHER_PAGE'
UNKNOWN_NATIVE = 'UNKNOWN_NO_NATIVE_TERMINAL_DECISION_RECEIPT'
HEX_PIN = re.compile('[0-9a-f]{64}')
# Same source vocabulary as installed exact_symbol.identity_shape; never map
# an archive identifier to an ASCII alias. Source-level sort remains ordinal.
MARKET_SYMBOL = re.compile(r'[A-Z0-9\u3400-\u4DBF\u4E00-\u9FFF'
                           r'\U00020000-\U0002A6DF\U0002A700-\U0002EBEF'
                           r'\U00030000-\U000323AF]{5,40}')


def need(ok, detail, **extra):
    if not ok:
        raise ValueError(json.dumps(dict(code='C11_OCT_CLOCK_' + detail, **extra), sort_keys=True))


def no_duplicate_fields(pairs):
    out = {}
    for k, v in pairs:
        need(k not in out, 'DUPLICATE_OBJECT_FIELD', field=k)
        out[k] = v
    return out


def regular_symbol(value):
    # The frozen universe includes non-ASCII exchange identifiers. Preserve
    # those exact owner keys; don't ASCII-normalize or use them as file paths.
    return (type(value) is str and value.endswith(('USDT', 'USDC'))
            and MARKET_SYMBOL.fullmatch(value) is not None)


@dataclass(frozen=True)
class ModeledCandidate:
    clock: int
    symbol: str

    @property
    def modeled_availability_ms(self):
        return self.clock

    @property
    def oi_sample_ms(self):
        return self.clock - FIVE


@dataclass(frozen=True)
class Clock:
    end_ms: int
    symbols: tuple[str, ...]

    def candidates(self):
        return (ModeledCandidate(self.end_ms, s) for s in self.symbols)


def roster(raw: bytes, pin: str, start: int = LO, stop: int = HI) -> tuple[Clock, ...]:
    actual = sha256(raw).hexdigest()
    need(HEX_PIN.fullmatch(pin) is not None and actual == pin, 'ELIGIBILITY_PIN',
         expected=pin, actual=actual)
    need(start < stop and start % FIVE == stop % FIVE == 0, 'OFF_GRID_RANGE')
    doc = json.loads(raw, object_pairs_hook=no_duplicate_fields)
    need(type(doc) is dict, 'WRONG_ROSTER_SHAPE')
    expected = set(range(start, stop, FIVE))
    need(all(type(k) is str and k.isascii() and k.isdecimal() and k == str(int(k))
             for k in doc), 'INVALID_CLOCK_KEY')
    found = {int(k) for k in doc}
    need(found == expected, 'MISSING_OR_UNEXPECTED_CLOCK',
         missing=min(expected - found, default=None), unexpected=min(found - expected, default=None))
    clocks = []
    for end in sorted(expected):
        members = doc[str(end)]
        need(type(members) is list and all(regular_symbol(s) for s in members)
             and len(set(members)) == len(members), 'INVALID_OR_DUPLICATE_CANDIDATE', clock=end)
        # Deterministic reporting order only. Native wallet must not interpret
        # alphabetical enumeration as a priority, rank, or lease.
        clocks.append(Clock(end, tuple(sorted(members))))
    return tuple(clocks)


Verdict = Literal['SIGNAL', 'STRATEGY_VETO', 'NO_SIGNAL']


@dataclass(frozen=True)
class CallbackReceipt:
    clock: int
    symbol: str
    verdict: Verdict
    reason: str
    route: str | None
    source_pin: str
    adapter: str


def candidate_trace(clocks: Iterable[Clock],
                    native: Callable[[ModeledCandidate], CallbackReceipt | None] | None = None
                    ) -> Iterator[dict]:
    """Return diagnostic observations only, not the final wallet comparator trace."""
    for frame in clocks:
        for item in frame.candidates():
            result = native(item) if native is not None else None
            row = dict(clock=item.clock, symbol=item.symbol, modeled_oi_sample=item.oi_sample_ms,
                       modeled_oi_available=item.modeled_availability_ms,
                       source=ARCHIVE_SCOPE, publisher=MISSING_PUBLISHER,
                       evidence_class='MODELED_ROSTER_ONLY', native_terminal=UNKNOWN_NATIVE)
            if result is not None:
                need(type(result) is CallbackReceipt and (result.clock, result.symbol)
                     == (item.clock, item.symbol), 'NATIVE_RECEIPT_FOREIGN_CLOCK_OR_SYMBOL',
                     clock=item.clock, symbol=item.symbol)
                need(result.verdict in ('SIGNAL', 'STRATEGY_VETO', 'NO_SIGNAL')
                     and type(result.reason) is str and bool(result.reason)
                     and type(result.adapter) is str and bool(result.adapter)
                     and type(result.source_pin) is str and HEX_PIN.fullmatch(result.source_pin) is not None
                     and (result.route is None or type(result.route) is str and bool(result.route)),
                     'NATIVE_RECEIPT_INVALID', clock=item.clock, symbol=item.symbol)
                row.update(evidence_class='PACKAGED_CALLBACK_UNDER_MODELED_ROSTER',
                           native_terminal=asdict(result))
            yield row


def summarize(clocks, rows):
    rows = iter(rows)
    coverage, first = Counter(), {}
    for frame in clocks:
        for candidate in frame.candidates():
            row = next(rows, None)
            need(row is not None and (row['clock'], row['symbol']) == (candidate.clock, candidate.symbol),
                 'TRACE_KEY_MISSING_OR_REORDERED', clock=candidate.clock, symbol=candidate.symbol)
            outcome = row['native_terminal']
            state = outcome if isinstance(outcome, str) else outcome['verdict']
            coverage[state] += 1
            first.setdefault(state, (candidate.clock, candidate.symbol))
    need(next(rows, None) is None, 'TRACE_HAS_UNEXPECTED_ROW')
    sizes = [len(c.symbols) for c in clocks]
    return dict(source=ARCHIVE_SCOPE, clocks=len(clocks), candidate_keys=sum(sizes),
                symbols=len({s for c in clocks for s in c.symbols}),
                empty_clock_count=sizes.count(0), max_members=max(sizes, default=0),
                exact_historical_publication_clocks=0, coverage=dict(coverage),
                first=first, first_clock=clocks[0].end_ms if clocks else None,
                last_clock=clocks[-1].end_ms if clocks else None)
