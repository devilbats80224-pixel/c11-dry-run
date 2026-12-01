"""Read-only validation for a modeled clock slice's actual packaged callback trace."""
from collections import Counter
import json

ROUTES = ('c11_nw5', 'c11_primary', 'c11_supplement')
Q = 900_000
ROW_KEYS = {'symbol', 'bar_E', 'route', 'terminal', 'reason', 'analytical_callbacks',
            'actual_callbacks', 'source_basis', 'frame_bound_signal'}
TERMINALS = {'NOT_DUE', 'UNAVAILABLE', 'NO_SIGNAL', 'SIGNAL', 'STRATEGY_VETO'}


def fail(code, **extra):
    raise ValueError(json.dumps(dict(code='C11_OCT_TRACE_' + code, **extra), sort_keys=True))


def validate(lines, clocks):
    it = iter(lines)
    hdr = json.loads(next(it, '{}'))
    total = Counter()
    first = {}
    wanted = ((e, s, route) for e, ss in clocks for s in ss for route in ROUTES)
    for e, s, route in wanted:
        row = json.loads(next(it, '{}'))
        if set(row) != ROW_KEYS or (row['bar_E'], row['symbol'], row['route']) != (e, s, route):
            fail('OUT_OF_ORDER_OR_MISSING', wanted=[e, s, route])
        terminal, reason = row['terminal'], row['reason']
        n, analytical = row['actual_callbacks'], row['analytical_callbacks']
        expected_due = route == 'c11_primary' and e % Q == 0
        if (type(n) is not int or n not in {0, 1} or type(analytical) is not int or n != analytical
                or terminal not in TERMINALS or type(reason) is not str or not reason
                or type(row['frame_bound_signal']) is not bool
                or row['frame_bound_signal'] != (terminal == 'SIGNAL')
                or (n and not expected_due)
                or (not n and terminal not in {'UNAVAILABLE', 'NOT_DUE'})
                or ((terminal == 'NOT_DUE') != (route == 'c11_primary' and not expected_due))):
            fail('FALSE_NATIVE_CALLBACK_OR_SIGNAL_CLASSIFICATION', key=[e, s, route])
        total[route, terminal] += 1
        if terminal == 'UNAVAILABLE':
            first.setdefault(route, dict(symbol=s, bar_E=e, reason=reason))
        total['actual'] += n
        total['rows'] += 1
    if next(it, None) is not None:
        fail('UNEXPECTED_ROW')
    if (hdr.get('actual_callbacks'), hdr.get('analytical_callbacks'), hdr.get('rows'),
            hdr.get('first_unavailable'), hdr.get('orders'), hdr.get('publisher_receipts')) != (
            total['actual'], total['actual'], total['rows'], first, 0, 0):
        fail('SUMMARY_DOES_NOT_MATCH_RECEIPTS')
    return {'verified_rows': total['rows'], 'verified_callbacks': total['actual'],
            'first_unavailable': first}
