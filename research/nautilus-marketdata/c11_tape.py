"""Produce offline close-boundary inputs for the original C11 strategy."""
from hashlib import sha256
import json
from pathlib import Path
import sys

from replay import MINUTE, STEPS, normalize

PIN = "be0574164a5fc6ac17f0d5ca54bcebfba6e1d274caa6007249941dba194c8f24"


def recovered_minute_grid(source, gap):
    starts = [r[0] for r in source]
    if not starts or starts != list(range(starts[0], starts[0] + MINUTE * len(starts), MINUTE)):
        raise ValueError("expected unique contiguous source minutes")
    if not 1 <= gap <= len(source):
        raise ValueError("outage outside input boundary")
    wire = {r[0]: r for r in source[gap:]}
    missing = [start for start in starts if start not in wire]
    archive = dict(zip(starts, source, strict=True))
    dup = 0
    for key in [*reversed(missing), missing[0]]:
        row = archive[key]
        if key in wire:
            if wire[key] != row:
                raise ValueError("conflicting minute")
            dup += 1
        wire[key] = row
    return [wire[k] for k in starts], {"recovered": len(missing), "duplicate_ignored": dup}


def decode(provider, sym, interval, rows):
    step = STEPS[interval]
    # The approved historical tape is already projected to seven fields.
    # Unused Binance-only fields are placeholders; no trade-count assertion.
    wire = [(t, *(str(v) for v in ohlcv), t + step - 1, str(quote), 0, "0", "0", "0")
            for t, *ohlcv, quote in rows]
    result = []
    for c in normalize(provider, sym, interval, wire):
        result.append([c.start, *(float(v) for v in (c.o, c.h, c.l, c.c, c.volume, c.quote_volume))])
    if result != rows:
        raise AssertionError(f"decoder changed archived strategy inputs: {provider}/{interval}")
    return result


def prepare(path):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("unexpected source SHA")
    tape = json.loads(raw)
    sym = tape["symbol"]
    out = {}
    for provider in ("ccxt", "nautilus"):
        for gap in (1, 4, 11, 15):
            cases, recovered = {}, {}
            for end, case in tape["cases"].items():
                minutes = decode(provider, sym, "1m", case["minute"])
                stitched, receipt = recovered_minute_grid(minutes, gap)
                cases[end] = dict(case, minute=stitched)
                recovered[end] = receipt
            out[f"{provider}:{gap}"] = {
                "tape": dict(tape, cases=cases, five=decode(provider, sym, "5m", tape["five"]),
                             quarter=decode(provider, sym, "15m", tape["quarter"])),
                "recovery": recovered,
            }
    return out


if __name__ == "__main__":
    print(json.dumps(prepare(Path(sys.argv[1])), separators=(",", ":")))
