"""Measure installed NW5 / sweep entry evidence with modeled candidate authority.

No worktree lending, live source/rank, order, strategy modifications, or ledger.
The isolated diagnostic does not mint a trusted retained lineage. When genuine
lineage is absent, NW5 analytical rule can be evaluated separately, not promoted
to a native route offer.
"""
import argparse
import ast
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from inspect import getfile, getsourcelines
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

from causal_bars import CausalBars, FIVE, MINUTE
from closed_oi_value import ClosedOiValue, OiFact
from live_signal_evidence import RuntimeRouteEvidence
from nw5_entry import Nw5Evidence, first_offer
from oi_deficit import read_owned_oi_tape
from october_contiguous_primary import Runtime, input_at, need

ROUTE_OI_SHA = '0332965c4fff05b08026f9970ec5e28f50955a9220660878a03f1dae2ecd6a9c'
AUTHORITY = 'MODELED_OI_ELIGIBILITY_NOT_ORIGINAL_OPENMARKET_LEASE'


class ArchiveObserver:
    """No HTTP emulation; project causal scalars through the native read contract."""
    def __init__(self, raw):
        self.series = {s: tuple(OiFact(s, t, t + FIVE, v) for t, v in p['oi'])
                       for s, p in raw.items()}

    def usd_oi_as_of(self, symbol, start, stop, as_of):
        return tuple(f for f in self.series[symbol] if start <= f.period_end <= stop and f.seen_at <= as_of)


def guard_names(fn):
    """For diagnostic output only: unmodified Python source guard for a None return."""
    lines, start = getsourcelines(fn)
    source = ''.join(lines)
    root = ast.parse(source)
    out = {}

    def descend(node, conditions=()):
        if isinstance(node, ast.Return):
            out[start + node.lineno - 1] = (conditions[-1] if conditions else 'END_OF_RULE')
            return
        if isinstance(node, ast.If):
            exact = ' '.join(ast.get_source_segment(source, node.test).split())
            for child in node.body:
                descend(child, (*conditions, exact))
            for child in node.orelse:
                descend(child, (*conditions, 'not (' + exact + ')'))
            return
        for child in ast.iter_child_nodes(node):
            descend(child, conditions)
    descend(root)
    return out


def explain_first_offer(store, tape, symbol, start, e, now, rows, names):
    last = []

    def capture(frame, event, value):
        if frame.f_code is first_offer.__code__:
            if event == 'return':
                last.append(frame.f_lineno)
            return capture
        return None

    old = sys.gettrace()
    try:
        sys.settrace(capture)
        offer = first_offer(store, tape, symbol, start, e, now, rows)
    finally:
        sys.settrace(old)
    need(len(last) == 1 and last[0] in names, 'NW5_ACTUAL_RULE_EXIT_MISSING', symbol=symbol, bar_E=e)
    guard = names[last[0]]
    if offer is not None:
        outcome = 'ANALYTICAL_KEEP' if offer.keep else 'ANALYTICAL_VETO'
    elif guard == 'end not in triggers':
        outcome = 'ANALYTICAL_NO_CURRENT_NW5_TRIGGER'
    else:
        outcome = 'NO_OFFER_ON_ANALYTICAL_BASIS'
    return dict(outcome=outcome, guard=guard, source_line=last[0])


def trace_routes(archive, oi, output):
    bars = CausalBars(':memory:')
    public = ArchiveObserver(oi)
    names = guard_names(first_offer)
    totals = Counter()
    results = []
    try:
        states = {s: Runtime(s, p, bars) for s, p in sorted(archive['markets'].items())}
        for e, candidates in archive['clocks']:
            for runtime in states.values():
                runtime.advance(e)
            now = e + 4000
            for symbol in candidates:
                rt = states[symbol]
                candidate = SimpleNamespace(symbol=symbol, pair=rt.pair, end=e, source=AUTHORITY)
                calls = Counter()

                def modeled_rank(found):
                    calls['rank'] += 1
                    return found is candidate and found.end == e and found.source == AUTHORITY

                def history(_bot, pair, sym, end):
                    need((pair, sym, end) == (rt.pair, symbol, e), 'NW5_RPD_CLOCK_SCOPE')
                    calls['rpd'] += 1
                    bars.rpd_progress(symbol, end, now)

                def forbid_query(*_):
                    raise AssertionError('C11_OCT_ROUTE_UNEXPECTED_NATIVE_NETWORK_FETCH')

                bot = SimpleNamespace(
                    exchange=SimpleNamespace(markets={rt.pair: dict(id=symbol,
                        info=dict(onboardDate=oi[symbol]['listing_ms']))}),
                    feed=SimpleNamespace(candidate=lambda pair: candidate if pair == rt.pair else None),
                    observed_ranked=modeled_rank, position_observer=SimpleNamespace(store=public),
                    entry_journal=SimpleNamespace(nw5_seen=lambda *_: False),
                    policy=SimpleNamespace(bars=bars, candles=SimpleNamespace(update_rpd=history, query=forbid_query)),
                )
                # Actual installed reader, never a substituted rule result.
                with patch('nw5_entry.wall_ms', return_value=now),                      patch('live_signal_evidence.now_ms', return_value=now):
                    nw5 = Nw5Evidence().read(bot, rt.pair, now)
                    sweep = RuntimeRouteEvidence(None).sweep(bot, rt.pair, now)
                need(calls['rank'] == 2, 'STRICT_ROUTE_GATE_NOT_REACHED', symbol=symbol, bar_E=e)
                reconstructed, missing = read_owned_oi_tape(public, symbol, e, now)
                start = reconstructed.episode(e) if not missing else None
                need(reconstructed.ratio(e) is not None and reconstructed.ratio(e) >= Decimal('.20'),
                     'ROSTER_CURRENT_OI_DIVERGENCE', symbol=symbol, bar_E=e)
                trust = bars.contract_segment(symbol, oi[symbol]['listing_ms'], now)
                # The detailed reason is source evidence, not inferred from a
                # market no-order: the actual route reader agreed with the
                # independent native assembler / custody check.
                if missing or start is None:
                    why = 'PRIOR_NEGATIVE_OI_BOUNDARY_MISSING'
                elif trust is None:
                    why = 'NATIVE_LISTING_OR_RETAINED_RPD_LINEAGE_UNAVAILABLE'
                else:
                    why = 'STRICT_ROUTE_RESULT_WHEN_LINEAGE_IS_AVAILABLE'
                if why != 'STRICT_ROUTE_RESULT_WHEN_LINEAGE_IS_AVAILABLE':
                    need(nw5 is None and sweep is None and calls['rpd'] == 0,
                         'ROUTE_CROSSED_MISSING_NATIVE_SOURCE', symbol=symbol, bar_E=e, reason=why)
                for route, result in (('c11_nw5', nw5), ('c11_supplement', sweep)):
                    outcome = 'UNAVAILABLE' if why != 'STRICT_ROUTE_RESULT_WHEN_LINEAGE_IS_AVAILABLE'                               else ('OFFER' if result is not None else 'NO_OFFER_UNCLASSIFIED')
                    results.append(dict(symbol=symbol, bar_E=e, route=route, terminal=outcome,
                        reason=why, source_basis=AUTHORITY, actual_callbacks=1, episode_start=start,
                        missing_oi_clocks=list(missing), analytical_callbacks=0, analytical=None))
                    totals[route, why] += 1
                if start is not None:
                    probe = results[-2]  # NW5 only; sweep has separate alternate seeded blockers.
                    seed = bars.segment(symbol)
                    f = bars.range(symbol, FIVE, seed.open_ms, e, now) if seed is not None else ()
                    if f and all(x.open_ms == f[0].open_ms + i * FIVE for i, x in enumerate(f)):
                        proof = explain_first_offer(bars, reconstructed, symbol, start, e, now, f, names)
                        probe.update(analytical_callbacks=1, analytical=proof)
                        totals['NW5_ANALYTICAL', proof['outcome']] += 1
                    else:
                        probe['analytical'] = dict(outcome='UNAVAILABLE', guard='ANALYTICAL_5M_HISTORY_MISSING')
        report = dict(source_basis=AUTHORITY, orders=0, original_publisher_receipts=0,
            rows=len(results), actual_callbacks=sum(r['actual_callbacks'] for r in results),
            analytical_callbacks=sum(r['analytical_callbacks'] for r in results),
            outcomes=[(*key, n) for key, n in sorted(totals.items())])
        wanted = [(e, s, r) for e, names in archive['clocks'] for s in names
                  for r in ('c11_nw5', 'c11_supplement')]
        need([(a['bar_E'], a['symbol'], a['route']) for a in results] == wanted
             and len(wanted) == 2758, 'ROUTE_KEY_COVERAGE', actual=len(results), expected=2758)

        with output.open('x') as f:
            f.write(json.dumps(report, sort_keys=True) + '\n')
            for row in results:
                f.write(json.dumps(row, sort_keys=True) + '\n')
        print('C11_OCT_CONTIGUOUS_NATIVE_ROUTE_READS', json.dumps(report, sort_keys=True), flush=True)
    finally:
        bars.db.close()


def run(tape, roster, route_tape, output, route_pin):
    for item in (Nw5Evidence, RuntimeRouteEvidence, ClosedOiValue):
        need(Path(getfile(item)).is_relative_to('/opt/c11_worker'), 'ORIGINAL_ROUTE_MODULE_NOT_PACKAGED')
    arch = input_at(tape, roster)
    raw = route_tape.read_bytes()
    need(sha256(raw).hexdigest() == route_pin, 'ROUTE_TAPE_SHA')
    oi = json.loads(raw)
    need(oi['schema'] == 'c11-oct-8h-route-oi-v1' and oi['market_sha256'] == sha256(tape.read_bytes()).hexdigest()
         and oi['markets'].keys() == arch['markets'].keys(), 'ROUTE_TAPE_SCOPE')
    trace_routes(arch, oi['markets'], output)


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    for arg in ('tape', 'roster', 'route_tape', 'output'):
        args.add_argument(arg, type=Path)
    args.add_argument('--route-pin', default=ROUTE_OI_SHA)
    p = args.parse_args()
    run(p.tape, p.roster, p.route_tape, p.output, p.route_pin)
