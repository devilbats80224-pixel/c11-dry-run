"""Run with the existing immutable C11 image, not an execution client."""
from importlib.metadata import version
import json
from pathlib import Path
import sys

sys.path[:0] = ["/opt/c11_owned_modules", "/opt/c11_worker",
                "/opt/c11_worker/ports", "/opt/c11_worker/strategy", "/reference"]
from C11NativePaperCandidate import C11NativePaperCandidate  # noqa: E402
from inspect import getfile  # noqa:E402
from test_night_archived_decision import KEEP, VETO, decision  # noqa: E402

if not Path(getfile(C11NativePaperCandidate)).is_relative_to("/opt/c11_worker/strategy"):
    raise RuntimeError("not the packaged C11 strategy")
if version("freqtrade") != "2026.10":
    raise RuntimeError("unexpected C11 engine")

expected = {
    "flat_veto": (False, None, "CLOSED5_REJECTED_BREAK", False, 72.0),
    "flat_keep": (True, "c11_primary", "PRIMARY_SIGNAL_ONLY", True, 90.4),
}
attempts = json.load(sys.stdin)
required = {f"{source}:{size}" for source in ("ccxt", "nautilus") for size in (1, 4, 11, 15)}
if set(attempts) != required:
    raise ValueError(f"expected {sorted(required)!r}, actual={sorted(attempts)!r}")
for label, attempt in sorted(attempts.items()):
    tape = attempt["tape"]
    for name, end in (("flat_veto", VETO), ("flat_keep", KEEP)):
        actual = decision(tape, end, 400)
        if actual != expected[name]:
            raise AssertionError(f"{label}/{name}: expected={expected[name]!r} actual={actual!r}")
        print(json.dumps({"source": label, "case": name, "result": actual,
                          "gap": attempt["recovery"][str(end)]}), flush=True)
    for negative in ("missing-minute", "future-minute"):
        actual = decision(tape, KEEP, 400, negative)
        if actual[0] or actual[3] or actual[2] not in (
                "NO_SAME_E_1M_CLOSE", "MINUTE_SERIES_INCOMPLETE", "NATIVE_INPUT_UNAVAILABLE"):
            raise AssertionError(f"{label}/{negative}: expected unknown without entry, actual={actual!r}")
        print(json.dumps({"source": label, "case": negative, "result": actual}), flush=True)
