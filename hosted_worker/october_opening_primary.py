"""Actual packaged NW15 callback per October opening candidate under modeled scope.

No fake published rank, account, order, or expected decision. Evidence can be
compared later against independent historical outputs. An analytical initial
RPD segment from the bar pre-roll is not a live persisted pre-October state.
"""
import argparse
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from hashlib import sha256
from importlib.metadata import version
import inspect
import json
from pathlib import Path
from unittest.mock import patch

from pandas import DataFrame, to_datetime

from C11NativePaperCandidate import C11NativePaperCandidate
from c11_primary_decision_seam_v1.primary_seam import BoundOI, Scope
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER, SegmentStart
from closed_minute_basis import project_closed_minutes
from entry_verdict_receipt import ACTIVE, ADMISSION

E = 1790784000000
OPEN_TAPE_SHA = 'e0f76ae3dcff84844040158130566cda2d7a02c45f01b43b4ce60e0dc1353978'
EXPECTED_IDENTITY = (
    'AGTUSDT', 'ARKUSDT', 'BERAUSDT', 'EPICUSDT', 'GTCUSDT', 'GWEIUSDT', 'KSMUSDT', 'MEWUSDT',
    'MOVRUSDT', 'NOMUSDT', 'PHAROSUSDT', 'REZUSDT', 'RIVERUSDT', 'SOMIUSDT', 'SOONUSDT', 'USUSDT', 'XVSUSDT',
)
VETO = ('OI20_BELOW_THRESHOLD', 'RPD5_NOT_LONG_NONNEGATIVE', 'CLOSED5_REJECTED_BREAK')
NO_SIGNAL = ('NO_PRIMARY_SIGNAL', 'NW15_NO_PRIMARY')
SOURCE = 'MODELED_BINANCE_USD_OI_NO_OPENMARKET_PUBLICATION'
COVER = 'ACTUAL_PACKAGED_FREQTRADE_NW15_CALLBACK_ANALYTICAL_RPD_PRE_ROLL'


def need(ok, code, **kwargs):
    if not ok:
        raise ValueError(json.dumps(dict(code='C11_OCT_OPEN_NATIVE_' + code, **kwargs), sort_keys=True))


def exact_bars(records, width, expected_count, *, E=E):
    rows = tuple(ClosedBar(t, t + width, *rest) for t, *rest in records)
    need(len(rows) == expected_count and all(r.valid(width) for r in rows)
         and tuple(r.open_ms for r in rows) == tuple(range(E - width * expected_count, E, width)),
         'CAUSAL_INPUT_GRID', width=width, got=len(rows), expected=expected_count)
    return rows


def callback(symbol, case, prime, *, E=E):
    pair = symbol[:-4] + '/USDT:USDT'
    now = E + 4000
    oi = case['oi']
    need([r[0] for r in oi] == [E - FIVE - 86_400_000, E - FIVE], 'MODELED_OI_TIME', symbol=symbol)
    with localcontext() as ctx:
        ctx.prec = 80
        a, b = [Decimal(r[1]) for r in oi]
        pct = (b - a) * 100 / a
        need(pct.is_finite() and pct >= 20, 'MODELED_OI_VALUE', symbol=symbol)
    db = CausalBars(':memory:')
    try:
        fives = exact_bars(case['five'][-prime:], FIVE, prime, E=E)
        quarters = exact_bars(case['quarter'], QUARTER, 260, E=E)
        minutes = exact_bars(case['minute'], MINUTE, 15, E=E)
        db.record(symbol, FIVE, fives)
        db.record(symbol, QUARTER, quarters)
        db.record(symbol, MINUTE, minutes)
        db.set_segment(SegmentStart(symbol, fives[0].open_ms, fives[0].received_ms))
        terminal = project_closed_minutes(db, symbol, QUARTER, E - QUARTER, E, now)
        need(type(terminal) is tuple and len(terminal) == 1, 'CANONICAL_TERMINAL_NOT_AVAILABLE', symbol=symbol)
        tuple_quot = (*quarters[:-1], terminal[0])
        # Archived strategy inputs are modeled by close times already validated;
        # they are not a reconstructed transport receipt or historical lease.
        state = db.rpd_progress(symbol, E, now)
        reads = []
        strategy = object.__new__(C11NativePaperCandidate)
        strategy.config = {'dry_run': True}

        def primary(p):
            need(p == pair, 'CALLBACK_FOR_WRONG_PAIR', symbol=symbol)
            reads.append(p)
            result = db.inputs(symbol, E, now, state=state.closed() if state is not None else None)
            return (None if result is None else dict(result, as_of_ms=now,
                        bound_oi=BoundOI(Scope(symbol, E), pct, E, E + MINUTE)))

        strategy.primary_inputs = primary
        frame = DataFrame([b.payload()[:5] for b in tuple_quot],
                          columns=('open', 'high', 'low', 'close', 'volume'))
        frame.insert(0, 'date', to_datetime([b.open_ms for b in tuple_quot], unit='ms', utc=True))
        active = ACTIVE.set(reason := [None])
        admit = ADMISSION.set(trace := {'pair': pair, 'end': None, 'reason': None, 'attempted': False})
        try:
            with patch('freqtrade.strategy.interface.dt_now',
                       return_value=datetime.fromtimestamp(now / 1000, timezone.utc)):
                processed = strategy.advise_entry(frame, {'pair': pair})
                signal, tag = strategy.get_entry_signal(pair, '15m', processed)
        finally:
            ADMISSION.reset(admit)
            ACTIVE.reset(active)
        need(reads == [pair], 'ORIGINAL_CALLBACK_COUNT', symbol=symbol, count=len(reads))
        pin = trace.get('primary_receipt')
        if signal:
            need(tag == 'c11_primary' and reason[0] == 'PRIMARY_SIGNAL_ONLY'
                 and pin is not None and pin.end == E and pin.pair == pair,
                 'NATIVE_SIGNAL_NOT_BOUND', symbol=symbol, tag=tag, reason=reason[0])
            verdict = 'SIGNAL'
        elif reason[0] in VETO:
            verdict = 'STRATEGY_VETO'
        elif reason[0] in NO_SIGNAL:
            verdict = 'NO_SIGNAL'
        else:
            verdict = 'UNKNOWN'
        return verdict, reason[0], bool(pin)
    finally:
        db.db.close()


def run(path, *, E=E, expected_symbols=EXPECTED_IDENTITY, pin=OPEN_TAPE_SHA,
        schema='c11-oct-open-primary-input-v1',
        input_source='MODELED_BINANCE_USD_OI_NOT_HISTORICAL_OPENMARKET'):
    need(Path(inspect.getfile(C11NativePaperCandidate)) ==
         Path('/opt/c11_worker/strategy/C11NativePaperCandidate.py'),
         'STRATEGY_IS_NOT_CANDIDATE_PACKAGE')
    actual_version = version('freqtrade')
    need(actual_version == '2026.10', 'ENGINE_VERSION', actual=actual_version)
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == pin, 'INPUT_CUSTODY_PIN', actual=sha256(raw).hexdigest())
    archive = json.loads(raw)
    need(archive['close_ms'] == E and archive['schema'] == schema
         and tuple(sorted(archive['cases'])) == expected_symbols
         and archive['source'] == input_source, 'INPUT_KEYS')
    out = []
    for symbol, case in sorted(archive['cases'].items()):
        if case['readiness'] != 'ROLLING_HISTORY_PRESENT_NOT_LIVE_RPD_CHECKPOINT':
            row = dict(symbol=symbol, clock=E, source=case['origin'], callbacks=0,
                       terminal='UNKNOWN', reason=case['readiness'], receipt=False)
        else:
            a, b = (callback(symbol, case, span, E=E) for span in (400, 260))
            # Not a strategy veto; disagreement exposes dependence on the initial
            # recurrence, which this archive cannot independently establish.
            verdict, why, proof = (a if a == b else ('UNKNOWN', 'OPENING_RPD_SEED_SENSITIVE', False))
            row = dict(symbol=symbol, clock=E, source=case['origin'], callbacks=2,
                       terminal=verdict, reason=why, receipt=proof,
                       sensitivity=None if a == b else [a, b])
        out.append(row)
    return dict(clock=E, scope=COVER, publisher=SOURCE, actual_transport_callbacks=0,
                complete_month=False, routes=('c11_primary',), rows=out)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    print(json.dumps(run(ap.parse_args().input), sort_keys=True, ensure_ascii=False), flush=True)
