"""Hosted bounded self-check for the continuous execution comparator contract."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from c11_continuous_trace import compare_execution, original_trace


def fill(e, side, qty, price, reason, net=None):
    return dict(E=e, col=1, side=side, qty=qty, price=price, fees=.1, funding=0,
                execution_clock=e, reason=reason, net=net)


fills = [fill(1, "BUY", 10, 3, "ENTRY"),
         fill(2, "SELL", 4, 2, "PARTIAL", -4.2),
         fill(3, "SELL", 6, 5, "FINAL", 11.8)]
fields = dict(attempts=[dict(symbol="AAAUSDT", E=1,
                            plan=dict(quantity=10, margin=6, leverage=5))],
              exposure=[dict(symbol="AAAUSDT", E=1, quantity=10)],
              closed=[dict(symbol="AAAUSDT", entry_E=1, exit_bar_E=3,
                           exit_time_proxy=3, qty=6, exit=5, reason="FINAL")])
done = dict(realized=7.6, terminal={})
expected = original_trace(fills, fields, done)
assert [r["event"] for r in expected] == ["ENTRY", "PARTIAL_EXIT", "EXIT"]
assert [r["sequence"] for r in expected] == [0, 1, 2]

# Synthetic controls test comparison, not a claim that a Worker was run.
native = dict(scope="NATIVE_ISOLATED_PAPER_EXECUTION",
              events=[dict(r, clock_basis="INDEPENDENT_ARCHIVED_MARKET_PROXY")
                      for r in expected])
assert compare_execution(expected, native)["status"] == "ARCHIVED_MODEL_EXECUTION_MATCH"
wrong = deepcopy(native)
wrong["events"][0]["margin"] = "5"
result = compare_execution(expected, wrong)
assert result["status"] == "EXECUTION_MISMATCH" and result["differences"][0][1] == "margin"
truncated = dict(native, events=native["events"][:2])
assert compare_execution(expected, truncated)["missing"] == [("AAAUSDT", 1, 2)]
uncertain = deepcopy(native)
uncertain["events"][1]["clock_basis"] = "UNKNOWN"
assert compare_execution(expected, uncertain)["status"] == "EXECUTION_UNVERIFIED_BASIS"
for bad, code in ((dict(native, scope="ORIGINAL_EXPECTED_EXECUTION_ONLY"), "C11_EXPECTED_AS_OBSERVED"),
                  (dict(native, events=native["events"] + native["events"][:1]),
                   "C11_DUPLICATE_OR_INVALID_EVENT_KEY")):
    try:
        compare_execution(expected, bad)
    except ValueError as exc:
        assert exc.args[0] == code
    else:
        raise AssertionError(code)
print("C11_CONTINUOUS_TRACE_COMPARATOR_CONTRACT_PASS")
