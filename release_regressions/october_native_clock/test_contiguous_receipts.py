from io import StringIO
import json
import pytest

from contiguous_receipts import ROUTES, validate

E = 1790784000000
S = 'AGTUSDT'
H = {'orders': 0, 'publisher_receipts': 0, 'rows': 3, 'actual_callbacks': 1, 'analytical_callbacks': 1,
     'first_unavailable': {r: dict(symbol=S, bar_E=E, reason='ABSENT_MODEL_SOURCE')
                           for r in ROUTES if r != 'c11_primary'}}


def print_roster(**kw):
    return [dict(symbol=S, bar_E=E, route=r, terminal=kw.get(r, 'UNAVAILABLE'),
                 reason='ABSENT_MODEL_SOURCE' if r != 'c11_primary' else 'TEST_NATIVE_CONTROL',
                 analytical_callbacks=1 if r == 'c11_primary' else 0,
                 actual_callbacks=1 if r == 'c11_primary' else 0,
                 source_basis='TEST_ONLY', frame_bound_signal=False)
            for r in ROUTES]


def lines(rows, header=H):
    return StringIO(''.join(json.dumps(data) + '\n' for data in (header, *rows)))


def test_terminal_counts_match_control_not_independent_historical_data():
    assert validate(lines(print_roster(c11_primary='NO_SIGNAL')), [(E, [S])]) == {
        'verified_rows': 3, 'verified_callbacks': 1, 'first_unavailable': H['first_unavailable']}


def test_preflight_with_broken_traces_fails_closed():
    with pytest.raises(ValueError, match='FALSE_NATIVE_CALLBACK_OR_SIGNAL_CLASSIFICATION'):
        validate(lines(print_roster(c11_primary='SIGNAL')), [(E, [S])])
    with pytest.raises(ValueError, match='OUT_OF_ORDER_OR_MISSING'):
        validate(lines(print_roster(c11_primary='NO_SIGNAL')[:-1]), [(E, [S])])
    with pytest.raises(ValueError, match='SUMMARY_DOES_NOT_MATCH_RECEIPTS'):
        validate(lines(print_roster(c11_primary='NO_SIGNAL'), dict(H, actual_callbacks=0)), [(E, [S])])
