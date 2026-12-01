"""Stream the packaged October NW15 callback once on each due modeled key.

Only public archives mark the reconstructed release time of input candles.
The runner creates no PaperBot, order, wallet or production source lease.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from hashlib import sha256
from importlib.metadata import version
from inspect import getfile
import json
from pathlib import Path
from unittest.mock import patch

from pandas import DataFrame, to_datetime

from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER, SegmentStart
from closed_minute_basis import project_closed_minutes
from C11NativePaperCandidate import C11NativePaperCandidate
from c11_primary_decision_seam_v1.primary_seam import BoundOI, Scope
from entry_verdict_receipt import ACTIVE, ADMISSION

LO, STOP = 1790784000000, 1790812800000
DAY = 86_400_000
TAPE_SHA = '43a546003119173adca68a360ce484108ffb92de8dbaea6c841d016fe9502384'
ROSTER_SHA = '9b535dca23342f19b3e19b093e4c959e0a763bf54aaba2ba0d973e2efc41c260'
ROUTES = ('c11_nw5', 'c11_primary', 'c11_supplement')
SCOPE = 'MODELED_ELIGIBILITY_AUTHORITY_CLOSED_BAR_ARCHIVE'
VETO = ('OI20_BELOW_THRESHOLD', 'RPD5_NOT_LONG_NONNEGATIVE', 'CLOSED5_REJECTED_BREAK')
NO_SIGNAL = ('NO_PRIMARY_SIGNAL', 'NW15_NO_PRIMARY')


def need(ok, code, **extra):
    if not ok:
        raise ValueError(json.dumps(dict(code='C11_OCT_CONTIGUOUS_' + code, **extra), sort_keys=True))


def rows_from(records, width, symbol):
    rows = tuple(ClosedBar(t, t + width, *b) for t, *b in records)
    need(all(a.open_ms < b.open_ms for a, b in zip(rows, rows[1:]))
         and all(q.valid(width) for q in rows), 'ARCHIVE_BAR_CLOCK_OR_GEOMETRY',
         symbol=symbol, width=width)
    return rows


def full_grid(rows, width, start, stop):
    return tuple(q.open_ms for q in rows) == tuple(range(start, stop, width))


def input_at(path, roster_path):
    buf = path.read_bytes()
    need(sha256(buf).hexdigest() == TAPE_SHA, 'INPUT_HASH', actual=sha256(buf).hexdigest())
    archive = json.loads(buf)
    published = roster_path.read_bytes()
    need(sha256(published).hexdigest() == archive['roster_pin'] == ROSTER_SHA, 'ROSTER_HASH')
    need(archive['schema'] == 'c11-oct-contiguous-input-v1' and archive['range_ms'] == [LO, STOP]
         and archive['origin'] == 'BINANCE_USD_OI_MODEL_NOT_ORIGINAL_OPENMARKET_PAGE', 'INPUT_SCOPE')
    originals = json.loads(published)
    expected = [(t, originals[str(t)]) for t in range(LO, STOP, FIVE)]
    need([(t, s) for t, s in archive['clocks']] == expected, 'CLOCK_OR_ELIGIBILITY_CHANGED')
    need(set(s for _, ss in expected for s in ss) == archive['markets'].keys(), 'MARKET_FEED_SCOPE')
    return archive


class Runtime:
    def __init__(self, symbol, tape, store):
        self.symbol, self.store = symbol, store
        self.pair = symbol[:-4] + '/' + symbol[-4:] + ':' + symbol[-4:]
        self.origin = tape['source']['origin']
        self.minutes = rows_from(tape['minute'], MINUTE, symbol)
        self.point = {int(stamp): Decimal(val) for stamp, val in tape['oi']}
        need(len(self.point) == len(tape['oi']), 'DUPLICATE_OI_OBSERVATION', symbol=symbol)
        q = rows_from(tape['quarter'], QUARTER, symbol)
        f = rows_from(tape['five'], FIVE, symbol)
        self.cursor = 0
        self.whole_five = 0
        self.whole_quarter = 0
        self.rpd_next = None
        self.estimate_reason = None
        if not full_grid(f, FIVE, LO - 400 * FIVE, LO):
            self.estimate_reason = 'FIRST_FIVE_MINUTE_PRE_ROLL_MISSING'
        elif not full_grid(q, QUARTER, LO - 260 * QUARTER, LO):
            self.estimate_reason = 'FIRST_QUARTER_MINUTE_PRE_ROLL_MISSING'
        else:
            store.record(symbol, FIVE, f)
            store.record(symbol, QUARTER, q)
            # Analytical initial state only. The installed recurrence is then
            # carried on one DB for the entire slice, including ineligible clocks.
            store.set_segment(SegmentStart(symbol, f[0].open_ms, f[0].received_ms))

    def advance(self, bar_e):
        db, s = self.store, self.symbol
        j = self.cursor
        while j < len(self.minutes) and self.minutes[j].received_ms <= bar_e:
            j += 1
        if j > self.cursor:
            db.record(s, MINUTE, self.minutes[self.cursor:j])
        self.cursor = j
        if bar_e > LO:
            based_five = project_closed_minutes(db, s, FIVE, bar_e - FIVE, bar_e, bar_e)
            if based_five:
                db.record(s, FIVE, based_five)
                self.whole_five += 1
            if bar_e % QUARTER == 0:
                based_q = project_closed_minutes(db, s, QUARTER, bar_e - QUARTER, bar_e, bar_e)
                if based_q:
                    db.record(s, QUARTER, based_q)
                    self.whole_quarter += 1
        started = db.rpd_progress(s, bar_e, bar_e)
        self.rpd_next = started.next_open if started is not None else None
        return started.closed() if self.rpd_next == bar_e else None


def no_event(rt, e, route, reason, state='UNAVAILABLE'):
    return dict(symbol=rt.symbol, bar_E=e, route=route, terminal=state, reason=reason,
                analytical_callbacks=0, actual_callbacks=0, source_basis=rt.origin,
                frame_bound_signal=False)


def primary(strategy, rt, e, rpd):
    db, s, pair = rt.store, rt.symbol, rt.pair
    out = no_event(rt, e, 'c11_primary', 'PRIMARY_PENDING')
    if rt.estimate_reason is not None:
        out['reason'] = rt.estimate_reason
        return out
    projected_terminal = project_closed_minutes(db, s, QUARTER, e - QUARTER, e, e)
    if not projected_terminal:
        out['reason'] = 'MODEL_SOURCE_NO_COMPLETE_TERMINAL_1M'
        return out
    prefix = db.strategy_quarters(s, e - 260 * QUARTER, e - QUARTER, e, terminal_end=e)
    if not prefix or not full_grid(prefix, QUARTER, e - 260 * QUARTER, e - QUARTER):
        out['reason'] = 'MODEL_SOURCE_NO_CONTIGUOUS_15M_PREFIX'
        return out
    a, b = (rt.point.get(t) for t in (e - FIVE - DAY, e - FIVE))
    if a is None or a <= 0 or b is None:
        out['reason'] = 'MODELED_USD_OI_ENDPOINT_MISSING'
        return out
    with localcontext() as ctx:
        ctx.prec = 80
        pct = (b - a) * 100 / a
    if not pct.is_finite() or pct < 20:
        out['reason'] = 'ARCHIVED_OI_DIFFERS_FROM_ELIGIBILITY'
        return out
    now = e + 4000
    assembled = (*prefix, *projected_terminal)
    df = DataFrame([row.payload()[:5] for row in assembled], columns=('open', 'high', 'low', 'close', 'volume'))
    df.insert(0, 'date', to_datetime([row.open_ms for row in assembled], unit='ms', utc=True))
    reads = []

    def evidence(which):
        need(which == pair, 'CALLBACK_PAIR_CHANGED', symbol=s, bar_E=e)
        reads.append(which)
        payload = db.inputs(s, e, now, state=rpd)
        return (None if payload is None else dict(payload, as_of_ms=now,
                    bound_oi=BoundOI(Scope(s, e), pct, e, e + MINUTE)))

    strategy.primary_inputs = evidence
    reason = [None]
    admission = {'pair': pair, 'end': None, 'reason': None, 'attempted': False}
    a, tick = ACTIVE.set(reason), ADMISSION.set(admission)
    try:
        with patch('freqtrade.strategy.interface.dt_now',
                   return_value=datetime.fromtimestamp(now / 1000, timezone.utc)):
            analyzed = strategy.advise_entry(df, {'pair': pair})
            signal, tag = strategy.get_entry_signal(pair, '15m', analyzed)
    finally:
        ACTIVE.reset(a)
        ADMISSION.reset(tick)
    need(reads == [pair], 'CALLBACK_COUNT_CHANGED', symbol=s, bar_E=e, actual=len(reads))
    proof = admission.get('primary_receipt')
    why = reason[0]
    if signal:
        need(tag == 'c11_primary' and why == 'PRIMARY_SIGNAL_ONLY' and proof is not None
             and proof.pair == pair and proof.end == e, 'SIGNAL_FRAME_OR_CLOCK_UNBOUND',
             symbol=s, bar_E=e, reason=why)
        out.update(terminal='SIGNAL', frame_bound_signal=True)
    elif why in VETO:
        out['terminal'] = 'STRATEGY_VETO'
    elif why in NO_SIGNAL:
        out['terminal'] = 'NO_SIGNAL'
    else:
        out['terminal'] = 'UNAVAILABLE'
        why = why or 'CALLBACK_WITHOUT_NATIVE_TERMINAL_REASON'
    return dict(out, reason=why, analytical_callbacks=1, actual_callbacks=1)


def run(tape, roster_path, output):
    need(Path(getfile(C11NativePaperCandidate)) == Path('/opt/c11_worker/strategy/C11NativePaperCandidate.py')
         and version('freqtrade') == '2026.10', 'NOT_INSTALLED_PACKAGE')
    archive = input_at(tape, roster_path)
    store = CausalBars(':memory:')
    count, first_unavailable = Counter(), {}
    total_cand = 0
    timeline = []
    actual_by_key = set()
    try:
        runtimes = {s: Runtime(s, v, store) for s, v in sorted(archive['markets'].items())}
        engine = object.__new__(C11NativePaperCandidate)
        engine.config = {'dry_run': True}
        for bar_e, candidates in archive['clocks']:
            states = {s: rt.advance(bar_e) for s, rt in runtimes.items()}
            total_cand += len(candidates)
            for s in candidates:
                rt = runtimes[s]
                for route in ROUTES:
                    if route == 'c11_primary' and bar_e % QUARTER:
                        row = no_event(rt, bar_e, route, 'NW15_NOT_ON_15M_CLOSE', 'NOT_DUE')
                    elif route == 'c11_primary':
                        row = primary(engine, rt, bar_e, states[s])
                    else:
                        # Original NW5/supplement entry begin with an exact
                        # accepted candidate + observed_ranked; a model is not
                        # that receipt. Do not count this as a strategy veto.
                        row = no_event(rt, bar_e, route, 'EXACT_ORIGINAL_RANK_AND_EPISODE_NOT_BOUND')
                    key = (bar_e, s, route)
                    need(key not in actual_by_key, 'DUPLICATE_TRACE_KEY', key=key)
                    actual_by_key.add(key)
                    timeline.append(row)
                    count[(route, row['terminal'])] += 1
                    if row['terminal'] == 'UNAVAILABLE':
                        first_unavailable.setdefault(route, dict(bar_E=bar_e, symbol=s, reason=row['reason']))
        provenance = Counter(r.origin for r in runtimes.values())
        stat = dict(clock_start=LO, clock_stop_exclusive=STOP, clocks=len(archive['clocks']),
                    modeled_keys=total_cand, symbols=len(runtimes), source_basis=SCOPE,
                    publisher_receipts=0, modeled_signal_only=True, orders=0, native_package='freqtrade-2026.10',
                    actual_callbacks=sum(r['actual_callbacks'] for r in timeline),
                    analytical_callbacks=sum(r['analytical_callbacks'] for r in timeline),
                    market_receipts=dict(provenance),
                    in_window_minutes=sum(rt.cursor for rt in runtimes.values()),
                    rolled_five_bars=sum(rt.whole_five for rt in runtimes.values()),
                    rolled_quarter_bars=sum(rt.whole_quarter for rt in runtimes.values()),
                    rows=len(timeline), statuses=[(*k, n) for k, n in sorted(count.items())],
                    first_unavailable=first_unavailable)
        with output.open('x') as f:
            f.write(json.dumps(stat, ensure_ascii=False, sort_keys=True) + '\n')
            for row in timeline:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n')
        print('C11_OCT_CONTIGUOUS_PACKAGED', json.dumps(stat, ensure_ascii=False, sort_keys=True), flush=True)
    finally:
        store.db.close()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    for option in ('tape', 'roster', 'output'):
        ap.add_argument(option, type=Path)
    args = ap.parse_args()
    run(args.tape, args.roster, args.output)
