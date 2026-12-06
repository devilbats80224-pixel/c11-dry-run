"""Compare frozen reference results only after a separately run native paper ledger."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from decimal import Decimal
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from c11_continuous_trace import close, compare_execution, number, original_trace, require

MINUTE = 60_000
WINDOWS = {'OCT': (1790784000000, 1793462400000),
           'NOV': (1793462400000, 1794844800000)}
MONEY_FIELDS = ('entry_fees', 'exit_fees', 'funding', 'realized_net')
TOLERANCE = '0.0000001'


def totals(events):
    total = {key: Decimal(0) for key in MONEY_FIELDS}
    for event in events:
        order = event['event']
        require(order in ('ENTRY', 'EXIT', 'PARTIAL_EXIT'), 'INVALID_EXECUTION_EVENT')
        fees = number(event['fees'])
        require(fees >= 0, 'NEGATIVE_ORDER_FEE')
        if order == 'ENTRY':
            require(event['realized'] is None, 'ENTRY_IS_NOT_REALIZED_PNL')
            total['entry_fees'] += fees
        else:
            total['exit_fees'] += fees
            total['realized_net'] += number(event['realized'])
        total['funding'] += number(event['funding'])
    return total


def earliest(expected, observed, result):
    seen = {}
    for e in (*observed, *expected):
        key = (e['symbol'], e['entry_E'], e['sequence'])
        seen[key] = min(e['bar_E'], seen.get(key, e['bar_E']))
    issues = [(seen[k], k, 'MISSING_NATIVE_EVENT', None) for k in result['missing']]
    issues += [(seen[k], k, 'UNEXPECTED_NATIVE_EVENT', None) for k in result['extra']]
    issues += [(seen[k], k, 'FIELD_MISMATCH', (field, x, y))
               for k, field, x, y in result['differences']]
    issues += [(seen[k], k, 'EXECUTION_CLOCK_BASIS_UNVERIFIED', None)
               for k in result['unverified_clock_basis']]
    if not issues:
        return None
    tick, key, kind, field = min(issues, key=lambda x: (x[0], x[1], x[2]))
    return dict(E=tick, symbol=key[0], entry_E=key[1], sequence=key[2],
                issue=kind, detail=field)


def strings(values):
    return {k: str(v) for k, v in values.items()}


def wallet_snapshot(events, *, terminal, decisions=None, expected_decision_keys=None,
                    pending_orders=None, window):
    counts = Counter(e['event'] for e in events)
    realized = defaultdict(Decimal)
    for e in events:
        if e['realized'] is not None:
            realized[e['symbol'], e['entry_E']] += number(e['realized'])
    row = dict(entries=counts['ENTRY'], closed_positions=counts['EXIT'],
               partial_exits=counts['PARTIAL_EXIT'], open_positions=len(terminal),
               pending_orders=(pending_orders if type(pending_orders) is int and pending_orders >= 0 else None),
               realized_profit=str(sum((x for x in realized.values() if x > 0), Decimal(0))),
               realized_loss=str(sum((x for x in realized.values() if x < 0), Decimal(0))),
               realized_net=str(sum(realized.values(), Decimal(0))),
               candidate_count=None, evaluated=None, accepted=None, no_signal=None,
               strategy_rejected=None, strategy_reject_reasons=None, not_evaluated_reasons=None,
               decision_evidence='NOT_PROVEN')
    if expected_decision_keys is None:
        return row
    row['decision_evidence'] = 'INVALID'
    if type(decisions) is not list or not decisions:
        return row
    seen = set()
    disposition, reject, missing = Counter(), Counter(), Counter()
    for item in decisions:
        if (type(item) is not dict or set(item) != {'symbol', 'bar_E', 'outcome', 'reason'}
                or type(item['symbol']) is not str or not item['symbol']
                or type(item['bar_E']) is not int or not window[0] <= item['bar_E'] < window[1]
                or type(item['outcome']) is not str or type(item['reason']) is not str
                or not item['reason'] or item['outcome'] not in {
                    'ACCEPTED', 'NO_SIGNAL', 'STRATEGY_REJECTED', 'NOT_EVALUATED', 'NOT_DUE'}):
            return row
        key = item['symbol'], item['bar_E']
        if key in seen:
            return row
        seen.add(key)
        disposition[item['outcome']] += 1
        if item['outcome'] == 'STRATEGY_REJECTED':
            reject[item['reason']] += 1
        elif item['outcome'] == 'NOT_EVALUATED':
            missing[item['reason']] += 1
    if seen != expected_decision_keys:
        return row
    row.update(candidate_count=len(seen), decision_evidence='MATCHED_INDEPENDENT_EXPECTED_KEYS',
               evaluated=len(seen)-disposition['NOT_EVALUATED']-disposition['NOT_DUE'],
               accepted=disposition['ACCEPTED'], no_signal=disposition['NO_SIGNAL'],
               strategy_rejected=disposition['STRATEGY_REJECTED'],
               strategy_reject_reasons=dict(sorted(reject.items())),
               not_evaluated_reasons=dict(sorted(missing.items())))
    return row


def compare_window(window, reference_events, reference_done, candidate, *, expected_decision_keys=None):
    start, stop = WINDOWS[window]
    ref = totals(reference_events)
    require(close(ref['realized_net'], reference_done['realized'], TOLERANCE), 'FROZEN_REALIZED_MISMATCH')
    report = dict(window=window, start_ms=start, stop_exclusive_ms=stop,
                  reference=strings(ref), candidate=None, net_difference=None,
                  first_execution_difference=None, reason=None,
                  snapshots={'reference': wallet_snapshot(reference_events, terminal=reference_done['terminal'],
                                                          window=(start, stop)), 'candidate': None})
    if candidate is None or candidate.get('scope') != 'NATIVE_ISOLATED_PAPER_EXECUTION':
        return dict(report, status='NOT_PROVEN', reason='NO_NATIVE_ISOLATED_LEDGER')
    if (candidate.get('window') != [start, stop]
            or candidate.get('minute_clocks') != (stop-start)//MINUTE
            or candidate.get('first_clock') != start
            or candidate.get('last_clock') != stop-MINUTE
            or candidate.get('daily_resets') != 0
            or candidate.get('wallet_count') != 1
            or candidate.get('reference_results_used_as_input') is not False
            or not re.fullmatch(r'sha256:[a-f0-9]{64}', str(candidate.get('image_id')))
            or not re.fullmatch(r'[a-f0-9]{64}', str(candidate.get('ledger_sha256')))
            or candidate.get('unresolved_required_inputs') != []
            or candidate.get('ledger_readback_complete') is not True):
        return dict(report, status='NOT_PROVEN', reason='INCOMPLETE_WINDOW_INPUT_OR_LEDGER_EVIDENCE')
    events = candidate['events']
    actual = totals(events)
    require(all(start <= row['bar_E'] <= stop for row in events), 'NATIVE_EVENT_OUTSIDE_WINDOW')
    aggregate = candidate['ledger_totals']
    require(set(aggregate) == set(MONEY_FIELDS), 'INDEPENDENT_LEDGER_TOTAL_FIELDS')
    if not all(close(actual[k], aggregate[k], TOLERANCE) for k in MONEY_FIELDS):
        return dict(report, status='NOT_PROVEN', reason='NATIVE_EVENT_TOTALS_DISAGREE_WITH_LEDGER')
    expected_terminal = {k: v['q'] for k, v in reference_done['terminal'].items()}
    terminal = candidate['terminal_positions']
    terminal_same = (expected_terminal.keys() == terminal.keys() and
                     all(close(q, terminal[k], TOLERANCE) for k, q in expected_terminal.items()))
    report['snapshots']['candidate'] = wallet_snapshot(
        events, terminal=terminal, window=(start, stop),
        decisions=candidate.get('candidate_decisions'),
        expected_decision_keys=expected_decision_keys,
        pending_orders=candidate.get('pending_orders'))
    difference = actual['realized_net'] - ref['realized_net']
    result = compare_execution(reference_events, candidate)
    first = earliest(reference_events, events, result)
    same = (result['status'] == 'ARCHIVED_MODEL_EXECUTION_MATCH'
            and close(difference, 0, TOLERANCE) and terminal_same)
    return dict(report, status='MATCHED_ARCHIVED_MODEL_LEDGER' if same else 'DIFFERENCE',
                candidate=strings(actual), net_difference=str(difference),
                first_execution_difference=first, terminal_positions_match=terminal_same,
                reason=None if same else 'EXECUTION_PNL_OR_TERMINAL_STATE_DIFFERS')


def main(argv):
    require(len(argv) == 7, 'USAGE_REFERENCE_DIR_AND_NATIVE_PROOF_PER_WINDOW')
    out = []
    # Load the frozen expected data downstream; neither engine imports this module.
    for name, directory, evidence in zip(argv[1::3], argv[2::3], argv[3::3]):
        require(name in WINDOWS, 'UNKNOWN_WINDOW', name)
        source = Path(directory)
        fills, fields, done = [json.loads((source/f'{key}.json').read_bytes())
                               for key in ('FILLS', 'FIELDS', 'DONE')]
        proof = None if evidence == '-' else json.loads(Path(evidence).read_bytes())
        out.append(compare_window(name, original_trace(fills, fields, done), done, proof))
    require({x['window'] for x in out} == set(WINDOWS), 'REQUIRE_BOTH_WINDOWS')
    print(json.dumps(dict(scope='ARCHIVED_MODEL_PROFIT_AND_EXECUTION_NOT_LIVE_OR_SIGNAL_PARITY', windows=out),
                     ensure_ascii=False, sort_keys=True))
    return 0 if all(x['status']=='MATCHED_ARCHIVED_MODEL_LEDGER' for x in out) else 2


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
