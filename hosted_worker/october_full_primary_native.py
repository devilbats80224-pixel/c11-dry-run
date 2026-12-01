"""Read-only modeled NW15 adapter; no bot, publisher, order, or wallet."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
from importlib.metadata import version
from inspect import getfile
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory

from causal_bars import CausalBars, ClosedBar, SegmentStart
from october_full_primary_reader import OCT, ROSTER_SHA, DAY, FIVE, QUARTER, WIDTHS, Result, _trace, trace

BASIS = "MODELED_HISTORICAL_CLOSED_ARCHIVE_NOT_ORIGINAL_RUNTIME"
PACKAGE_STRATEGY = Path("/opt/c11_worker/strategy/C11NativePaperCandidate.py")


class NativePrimary:
    def __init__(self, store, engine, callback, begin=OCT[0], anchors=None):
        self.store = store
        self.engine = engine
        self.callback = callback
        self.begin = begin
        self.end = begin - FIVE
        self.anchors = dict(anchors or {})
        self.pending = defaultdict(list)
        self.points = defaultdict(dict)
        self.checkpoints = {}

    def observe(self, row):
        symbol, kind, stamp, seen = (row[k] for k in ("symbol", "kind", "stamp", "visible_ms"))
        if kind == "usd_oi":
            from decimal import Decimal
            self.points[symbol][stamp] = Decimal(row["value"])
            return
        bar = ClosedBar(stamp, seen, *map(float, row["value"]))
        self.pending[symbol, WIDTHS[kind]].append(bar)

    def advance(self, end):
        if end != self.end + FIVE:
            raise ValueError(f"C11_OCT_NATIVE_CLOCK expected={self.end + FIVE} actual={end}")
        changed_fives = set()
        for (symbol, width), observations in self.pending.items():
            # Compiler supplies one canonical 5m/15m observation per stamp; do
            # not silently overwrite it by reprojecting historical 1m.
            self.store.record(symbol, width, observations)
            if width == FIVE:
                changed_fives.add(symbol)
        self.pending.clear()
        for symbol in sorted(changed_fives):
            anchor = self.anchors.get(symbol, self.begin - 400 * FIVE)
            if self.store.segment(symbol) is None:
                if end < anchor + 400 * FIVE:
                    continue
                warm = self.store.range(symbol, FIVE, anchor, anchor + 400 * FIVE, end)
                if tuple(r.open_ms for r in warm) != tuple(range(anchor, anchor + 400 * FIVE, FIVE)):
                    continue
                # This is an internal recurrence seed over proved closed input,
                # not listing, a retained live receipt or a publisher lease.
                self.store.set_segment(SegmentStart(symbol, anchor, end))
            state = self.store.rpd_progress(symbol, end, end)
            self.checkpoints[symbol] = (end, state.closed()
                                        if state is not None and state.next_open == end else None)
        self.end = end

    def primary(self, symbol, end):
        if end != self.end or end % QUARTER:
            raise ValueError("C11_OCT_NATIVE_CALLBACK_OUT_OF_PHASE")
        if self.store.segment(symbol) is None:
            return Result("UNAVAILABLE", "MODEL_RPD5_CAUSAL_400_BAR_WARMUP_MISSING")
        state_clock, rpd = self.checkpoints.get(symbol, (None, None))
        if state_clock != end or rpd is None:
            return Result("UNAVAILABLE", "MODEL_RPD5_SAME_CLOCK_STATE_UNKNOWN")
        runtime = SimpleNamespace(symbol=symbol, store=self.store,
                                  pair=f"{symbol[:-4]}/USDT:USDT", origin=BASIS,
                                  point=self.points[symbol], estimate_reason=None)
        out = self.callback(self.engine, runtime, end, rpd)
        return Result(out["terminal"], out["reason"], out["actual_callbacks"])


def packaged(store, **kw):
    from october_contiguous_primary import primary, C11NativePaperCandidate
    if Path(getfile(C11NativePaperCandidate)) != PACKAGE_STRATEGY or version("freqtrade") != "2026.10":
        raise RuntimeError("C11_OCT_FULL_NATIVE_REQUIRES_INSTALLED_FREQTRADE_2026_10")
    engine = object.__new__(C11NativePaperCandidate)
    engine.config = {"dry_run": True}
    return NativePrimary(store, engine, primary, **kw)


def main():
    parser = ArgumentParser()
    parser.add_argument("shards", type=Path)
    parser.add_argument("manifest_sha")
    parser.add_argument("roster", type=Path)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--day-zero", action="store_true",
                        help="preflight a partial manifest with an exact 288-clock roster subset")
    args = parser.parse_args()
    original_path = args.shards / ("day-00.partial-reader-manifest.json"
                                    if args.day_zero else "manifest.json")
    manifest_bytes = original_path.read_bytes()
    if sha256(manifest_bytes).hexdigest() != args.manifest_sha:
        raise ValueError("C11_OCT_NATIVE_MANIFEST_HASH")
    manifest = json.loads(manifest_bytes)
    anchors = manifest.get("rpd_seed_open_ms", {})
    if not isinstance(anchors, dict) or any(type(t) is not int or t < 0 or t % FIVE
                                            for t in anchors.values()):
        raise ValueError("C11_OCT_NATIVE_INVALID_SEED_CONTRACT")
    store = CausalBars(":memory:")
    try:
        evaluator = packaged(store, anchors=anchors)
        output = args.trace.with_name(args.trace.name + ".partial")
        with output.open("x") as stream:
            def emit(row):
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            if args.day_zero:
                roster_raw = args.roster.read_bytes()
                if (sha256(roster_raw).hexdigest() != ROSTER_SHA
                        or manifest["eligible_sha256"] != ROSTER_SHA
                        or manifest["window"] != list(OCT)):
                    raise ValueError("C11_OCT_PARTIAL_REQUIRES_CANONICAL_ROSTER")
                start, end = OCT[0], OCT[0] + DAY
                whole = json.loads(roster_raw)
                subset = {str(e): whole[str(e)] for e in range(start, end, FIVE)}
                with TemporaryDirectory() as temp_dir:
                    dirpath = Path(temp_dir)
                    path = dirpath / "roster.json"
                    raw = json.dumps(subset, ensure_ascii=False, separators=(",", ":")).encode()
                    path.write_bytes(raw)
                    roster_pin = sha256(raw).hexdigest()
                    reduced = json.dumps(dict(manifest, window=[start, end],
                                              eligible_sha256=roster_pin)).encode()
                    (dirpath / "manifest.json").write_bytes(reduced)
                    (dirpath / "day-00.jsonl.gz").symlink_to((args.shards / "day-00.jsonl.gz").resolve())
                    stats = _trace(dirpath, sha256(reduced).hexdigest(), path, evaluator, emit,
                                   (start, end), roster_pin, (288, 4527, 50, 1503))
            else:
                stats = trace(args.shards, args.manifest_sha, args.roster, evaluator, emit)
        # Never overwrite a preexisting report; retain incomplete output for diagnosis.
        args.trace.hardlink_to(output)
        output.unlink()
        print(json.dumps(dict(stats, evaluator_basis=BASIS), sort_keys=True))
    finally:
        store.db.close()


if __name__ == "__main__":
    main()
