"""Normalize verified original C11 report outputs for downstream parity checks.

These records are expected outputs, never inputs to a Worker simulation.
"""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
import sys


def require(condition, code, context=None):
    if not condition:
        raise ValueError(code, context)


def number(value):
    n = Decimal(str(value))
    require(n.is_finite(), "C11_NONFINITE")
    return n


def close(a, b, tolerance="0.000000001"):
    return abs(number(a) - number(b)) <= Decimal(tolerance)


def original_trace(fills, fields, done):
    expected_attempts = iter(fields["attempts"])
    expected_exposure = iter(fields["exposure"])
    by_col, by_symbol, active = {}, {}, {}
    expected_exits = {
        (r["symbol"], r["entry_E"]): r for r in fields["closed"]
    }
    require(len(expected_exits) == len(fields["closed"]),
            "C11_DUPLICATE_CLOSED_EPOCH")
    output, realized = [], Decimal(0)
    for fill in fills:
        e, wire, col = (fill[k] for k in ("E", "execution_clock", "col"))
        require(type(e) is int and type(wire) is int and type(col) is int
                and e > 0 and 0 < wire <= e and col >= 0, "C11_CLOCK_OR_COL", e)
        qty, price = number(fill["qty"]), number(fill["price"])
        require(qty > 0 and price > 0 and number(fill["fees"]) >= 0,
                "C11_INVALID_FILL", (col, e))
        if fill["side"] == "BUY":
            attempt, exposure = next(expected_attempts, None), next(expected_exposure, None)
            require(attempt is not None and exposure is not None
                    and attempt["E"] == exposure["E"] == e
                    and attempt["symbol"] == exposure["symbol"]
                    and close(attempt["plan"]["quantity"], qty)
                    and close(exposure["quantity"], qty), "C11_BUY_IDENTITY", (col, e))
            symbol = attempt["symbol"]
            require(isinstance(symbol, str) and bool(symbol) and col not in active
                    and by_col.setdefault(col, symbol) == symbol
                    and by_symbol.setdefault(symbol, col) == col,
                    "C11_AMBIGUOUS_COL", (symbol, col, e))
            require(fill["reason"] == "ENTRY" and fill["net"] is None,
                    "C11_BUY_CLASS", (symbol, e))
            active[col] = [e, qty, 0]
            margin = attempt["plan"]["margin"]
            require(close(margin, qty * price / number(attempt["plan"]["leverage"])),
                    "C11_BUY_MARGIN", (symbol, e))
            action = "ENTRY"
        else:
            require(fill["side"] == "SELL" and col in active and fill["net"] is not None,
                    "C11_UNBOUND_CLOSE", (col, e))
            symbol = by_col[col]
            state = active[col]
            require(e >= state[0] and (qty <= state[1] or close(qty, state[1])),
                    "C11_CLOSE_BAD_QTY_OR_EPOCH", (symbol, e))
            state[2] += 1
            margin = None
            realized += number(fill["net"])
            if close(qty, state[1]):
                action = "EXIT"
                exit_row = expected_exits.pop((symbol, state[0]), None)
                require(exit_row is not None and exit_row["reason"] == fill["reason"]
                        and exit_row["exit_bar_E"] == e
                        and exit_row["exit_time_proxy"] == wire
                        and close(exit_row["qty"], qty) and close(exit_row["exit"], price),
                        "C11_EXIT_IDENTITY", (symbol, state[0], e))
            else:
                action = "PARTIAL_EXIT"
                state[1] -= qty
        entry_e, _, sequence = active[col]
        output.append(dict(symbol=symbol, entry_E=entry_e, sequence=sequence,
                           event=action, bar_E=e, execution_clock_proxy=wire,
                           reason=fill["reason"], quantity=str(qty), price=str(price),
                           margin=None if margin is None else str(number(margin)),
                           fees=str(number(fill["fees"])), funding=str(number(fill["funding"])),
                           realized=None if fill["net"] is None else str(number(fill["net"]))))
        if action == "EXIT":
            del active[col]

    require(next(expected_attempts, None) is None and next(expected_exposure, None) is None
            and not expected_exits, "C11_UNUSED_EXPECTED_ROWS")
    terminal = {by_col[c]: q for c, (_, q, _) in active.items()}
    require(terminal.keys() == done["terminal"].keys()
            and all(close(q, done["terminal"][s]["q"]) for s, q in terminal.items()),
            "C11_TERMINAL_POSITION_DIVERGENCE")
    require(close(realized, done["realized"], "0.0000001"), "C11_REALIZED_DIVERGENCE")
    return output



def evidence_index(events):
    result = {}
    for row in events:
        key = (row["symbol"], row["entry_E"], row["sequence"])
        require(isinstance(key[0], str) and bool(key[0])
                and type(key[1]) is int and key[1] > 0
                and type(key[2]) is int and key[2] >= 0
                and key not in result, "C11_DUPLICATE_OR_INVALID_EVENT_KEY", key)
        result[key] = row
    return result


def compare_execution(expected_events, native_evidence):
    """Compare economics against independently produced lifecycle events only."""
    require(native_evidence.get("scope") == "NATIVE_ISOLATED_PAPER_EXECUTION",
            "C11_EXPECTED_AS_OBSERVED")
    expected, actual = (evidence_index(rows) for rows in
                        (expected_events, native_evidence["events"]))
    require(bool(expected), "C11_EMPTY_EXPECTED")
    missing, extra, differences, insufficient = [], [], [], []
    for k in sorted(expected.keys() | actual.keys()):
        if k not in actual:
            missing.append(k)
            continue
        if k not in expected:
            extra.append(k)
            continue
        e, a = expected[k], actual[k]
        if a.get("clock_basis") != "INDEPENDENT_ARCHIVED_MARKET_PROXY":
            insufficient.append(k)
        for name in ("event", "bar_E", "reason", "execution_clock_proxy",
                     "quantity", "price", "margin", "fees", "funding", "realized"):
            if name not in a:
                differences.append((k, name, e[name], "MISSING_FIELD"))
                continue
            ea, aa = e[name], a[name]
            same = ea == aa
            if ea is not None and aa is not None and name in {
                    "quantity", "price", "margin", "fees", "funding", "realized"}:
                tolerance = "0.0000001" if name in {"fees", "funding", "realized"} else "0"
                same = close(ea, aa, tolerance)
            if not same:
                differences.append((k, name, ea, aa))
    return dict(status=("EXECUTION_MISMATCH" if missing or extra or differences else
                        "EXECUTION_UNVERIFIED_BASIS" if insufficient else
                        "ARCHIVED_MODEL_EXECUTION_MATCH"),
                scope="EXECUTION_ONLY_NOT_CANDIDATE_DECISION_PARITY",
                expected_rows=len(expected), observed_rows=len(actual),
                missing=missing, extra=extra, differences=differences,
                unverified_clock_basis=insufficient)

def main():
    root = Path(sys.argv[1])
    docs = [json.loads((root / f"{n}.json").read_bytes())
            for n in ("FILLS", "FIELDS", "DONE")]
    trace = original_trace(*docs)
    if len(sys.argv) == 2:
        print(json.dumps({"scope": "ORIGINAL_EXPECTED_EXECUTION_ONLY", "events": trace},
                         ensure_ascii=False))
        return 0
    require(len(sys.argv) == 3, "C11_BAD_ARGUMENTS")
    proof = json.loads(Path(sys.argv[2]).read_bytes())
    result = compare_execution(trace, proof)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "ARCHIVED_MODEL_EXECUTION_MATCH" else 2


if __name__ == "__main__":
    raise SystemExit(main())
