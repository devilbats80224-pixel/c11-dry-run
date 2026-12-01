"""Packaged actual C11/Freqtrade callback on original NIGHT October public inputs.

Only clocks and test boundary authority are injected, not the NW/RPD/entry
verdict. This is an archive decision-layer probe, not order execution, an
authenticated historical publisher receipt, or a real genesis checkpoint.
"""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import sys
from unittest.mock import patch

from pandas import DataFrame, to_datetime

from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER, SegmentStart
from c11_primary_decision_seam_v1.exact_rpd5_join import join, Scope
from c11_primary_decision_seam_v1.primary_seam import BoundOI
from C11NativePaperCandidate import C11NativePaperCandidate
from entry_verdict_receipt import ACTIVE, ADMISSION

FIXTURE = 'be0574164a5fc6ac17f0d5ca54bcebfba6e1d274caa6007249941dba194c8f24'
VETO, KEEP = 1791020700000, 1791024300000
SYMBOL, PAIR = 'NIGHTUSDT', 'NIGHT/USDT:USDT'


def require(ok, phase, expected, actual):
    if not ok:
        raise AssertionError(f'C11_OCT_NIGHT_{phase} expected={expected!r}; actual={actual!r}')


def select(rows, width, count, end, mode):
    chosen = [r for r in rows if end - width * count <= r[0] < end]
    require([r[0] for r in chosen] == list(range(end - width * count, end, width)),
            'SOURCE_GRID', count, len(chosen))
    return [ClosedBar(row[0], (end + 8000 if mode == 'future-minute' and row[0] == end - MINUTE
                              else row[0] + width), *row[1:])
            for row in chosen if mode != 'missing-minute' or row[0] != end - MINUTE]


def decision(tape, end, prime, mode='complete'):
    now = end + 4000
    fives = select(tape['five'], FIVE, prime, end, 'complete')
    quarters = select(tape['quarter'], QUARTER, 260, end, 'complete')
    case = tape['cases'][str(end)]
    raw = select(case['minute'], MINUTE, 15, end, mode)
    (earlier, anchor), (newer, current) = case['oi']
    require((earlier, newer) == (end - FIVE - 86400000, end - FIVE),
            'ORIGINAL_OI_PROXY_CLOCK', (end - FIVE - 86400000, end - FIVE), (earlier, newer))
    pct = (Decimal(current) / Decimal(anchor) - 1) * 100
    require(pct > 20, 'ORIGINAL_OI_PROXY_QUALIFIES', '>20', pct)
    db = CausalBars(':memory:')
    try:
        # Analytical fixture-only recurrence seeds (two proven-equivalent spans).
        # This does not manufacture or assert a listing/genesis attestation.
        start = fives[0].open_ms
        db.set_segment(SegmentStart(SYMBOL, start, start + FIVE))
        db.record(SYMBOL, FIVE, fives)
        db.record(SYMBOL, QUARTER, quarters)
        db.record(SYMBOL, MINUTE, raw)
        state = db.rpd_progress(SYMBOL, end, now)
        key = Scope(SYMBOL, end)
        require(state is not None and state.next_open == end, 'RPD_CHECKPOINT', end,
                None if state is None else state.next_open)
        status, _ = join(key, now, [state.closed()])
        require(status == 'PASS', 'INDEPENDENT_RPD', 'PASS', status)
        scanned = []

        def inputs(pair):
            require(pair == PAIR, 'CALLBACK_PAIR', PAIR, pair)
            scanned.append((pair, end))
            value = db.inputs(SYMBOL, end, now, state=state.closed())
            if value is None:
                return None
            return dict(value, as_of_ms=now, bound_oi=BoundOI(key, pct, end, end + MINUTE))

        strategy = object.__new__(C11NativePaperCandidate)
        strategy.config = {'dry_run': True}
        strategy.primary_inputs = inputs
        frame = DataFrame([r.payload()[:5] for r in quarters],
                          columns=('open', 'high', 'low', 'close', 'volume'))
        frame['date'] = to_datetime([r.open_ms for r in quarters], unit='ms', utc=True)
        frame = frame.loc[:, ['date', 'open', 'high', 'low', 'close', 'volume']]
        active = ACTIVE.set(reason := [None])
        admit = ADMISSION.set(trace := {'pair': PAIR, 'end': None, 'reason': None, 'attempted': False})
        try:
            with patch('freqtrade.strategy.interface.dt_now',
                       return_value=datetime.fromtimestamp(now / 1000, timezone.utc)):
                analyzed = strategy.advise_entry(frame, {'pair': PAIR})
                signal, tag = strategy.get_entry_signal(PAIR, '15m', analyzed)
        finally:
            ADMISSION.reset(admit)
            ACTIVE.reset(active)
        require(scanned == [(PAIR, end)], 'ONE_ORIGINAL_CALLBACK', 1, len(scanned))
        return (bool(signal), tag, reason[0], trace.get('primary_receipt') is not None,
                state.closed().last_long_score)
    finally:
        db.db.close()


def main(path):
    require(version('freqtrade') == '2026.10', 'ENGINE_VERSION', '2026.10', version('freqtrade'))
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == FIXTURE, 'FIXTURE_PIN', FIXTURE, sha256(raw).hexdigest())
    tape = json.loads(raw)
    require(tape['symbol'] == SYMBOL and tape['schema'] == 1, 'FIXTURE_SCOPE', SYMBOL, tape['symbol'])
    require(set(tape['cases']) == {str(VETO), str(KEEP)}, 'FIXTURE_KEYS', 'two exact windows',
            len(tape['cases']))
    for name, end, expected in (
        ('flat_veto', VETO, (False, None, 'CLOSED5_REJECTED_BREAK', False, 72.0)),
        ('flat_keep', KEEP, (True, 'c11_primary', 'PRIMARY_SIGNAL_ONLY', True, 90.4)),
    ):
        a = decision(tape, end, 400)
        b = decision(tape, end, 260)
        require(a == b == expected, name.upper(), expected, (a, b))
        print('C11_OCT_NIGHT_ARCHIVE_DECISION', name, end, a, flush=True)
    for mode in ('missing-minute', 'future-minute'):
        result = decision(tape, KEEP, 400, mode)
        require(not result[0] and not result[3] and result[2] in ('NO_SAME_E_1M_CLOSE',
                'MINUTE_SERIES_INCOMPLETE', 'NATIVE_INPUT_UNAVAILABLE'),
                'NO_FUTURE_OR_MISSING_PRICE_SIGNAL', 'no signal/receipt on unknown causal data', result)
    print('C11_OCT_NIGHT_MISSING_AND_FUTURE_MINUTES_STAY_UNKNOWN', flush=True)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
