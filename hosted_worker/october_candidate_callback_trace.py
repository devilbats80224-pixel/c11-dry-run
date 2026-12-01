"""Candidate trace adapter for independently pinned archive fixtures.

Run against the selected offline candidate package, never the incumbent. This
small fixture exercises only two NIGHT primary decisions. No NW5, sweep,
position, order, wallet, source publication, or complete-window claim is made.
"""
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
import argparse
import json
import sys

D = Path(__file__).resolve().parent
if __name__ == '__main__':
    sys.path.insert(0, str(D.parent / 'release_regressions/october_native_clock'))
from clock_trace import CallbackReceipt, candidate_trace, need, roster, summarize  # noqa: E402
from test_night_archived_decision import FIXTURE, KEEP, SYMBOL, VETO, decision  # noqa: E402

SCOPE = 'PACKAGED_FREQTRADE_2026.10_PRIMARY_CALLBACK_PINNED_PUBLIC_TAPE'
UNKNOWN = frozenset(('NATIVE_INPUT_UNAVAILABLE', 'NO_SAME_E_1M_CLOSE',
                     'MINUTE_SERIES_INCOMPLETE', 'RPD5_SAME_E_UNKNOWN', 'GAP_OR_WARMUP'))


def make_native(tape_path, decision_callback=decision, execution_identity=version):
    # Dependency parameters aid offline harness-level tests; production runtime
    # imports nothing from this file and no trading is started.
    actual = execution_identity('freqtrade')
    need(actual == '2026.10', 'NATIVE_ENGINE_VERSION', actual=actual)
    raw = tape_path.read_bytes()
    need(sha256(raw).hexdigest() == FIXTURE, 'NIGHT_TAPE_PIN', file=tape_path.name)
    tape = json.loads(raw)
    need(tape['symbol'] == SYMBOL and set(tape['cases']) == {str(VETO), str(KEEP)},
         'NIGHT_TAPE_KEYS', symbol=SYMBOL)
    counts = {}

    def native(x):
        if x.symbol != SYMBOL or str(x.clock) not in tape['cases']:
            return None
        key = (x.clock, x.symbol)
        need(key not in counts, 'REPEATED_CALLBACK_ATTEMPT', clock=x.clock, symbol=x.symbol)
        counts[key] = counts.get(key, 0) + 1
        signal, tag, reason, primary_receipt, _rpd = decision_callback(tape, x.clock, 400)
        if signal:
            need(primary_receipt and tag == 'c11_primary' and reason == 'PRIMARY_SIGNAL_ONLY',
                 'SIGNAL_NOT_FRAME_BOUND', clock=x.clock, symbol=x.symbol)
            verdict = 'SIGNAL'
        elif primary_receipt or tag:
            need(False, 'RECEIPT_WITHOUT_SIGNAL', clock=x.clock, symbol=x.symbol)
        elif reason in UNKNOWN:
            return None
        elif reason == 'NO_PRIMARY_SIGNAL':
            verdict = 'NO_SIGNAL'
        elif reason in ('CLOSED5_REJECTED_BREAK', 'RPD5_NOT_LONG_NONNEGATIVE', 'OI20_BELOW_THRESHOLD'):
            verdict = 'STRATEGY_VETO'
        else:
            # A recognized native strategy rule is not interchangeable with a
            # reason showing an unavailable input or non-strategy veto.
            need(False, 'UNCLASSIFIED_NATIVE_TERMINAL', clock=x.clock, symbol=x.symbol, reason=reason)
        return CallbackReceipt(x.clock, x.symbol, verdict, reason, 'c11_primary', FIXTURE, SCOPE)

    return native, counts


def run(path, pin, tape, start, stop):
    frames = roster(path.read_bytes(), pin, start, stop)
    native, counts = make_native(tape)
    out = summarize(frames, candidate_trace(frames, native))
    out.update(engine='freqtrade-2026.10', scope=SCOPE, attempted_callbacks=len(counts),
               actual_historical_candidate_roster=False)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('roster', type=Path)
    parser.add_argument('pin')
    parser.add_argument('tape', type=Path)
    def iso_millis(value):
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ValueError('explicit UTC offset required')
        return int(dt.astimezone(timezone.utc).timestamp() * 1000)
    parser.add_argument('start', type=iso_millis)
    parser.add_argument('stop', type=iso_millis)
    args = parser.parse_args()
    print(json.dumps(run(args.roster, args.pin, args.tape, args.start, args.stop),
                     ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == '__main__':
    main()
