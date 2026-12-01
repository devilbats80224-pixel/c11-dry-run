"""Small adapter controls and an optional, installed offline NIGHT callback."""
from gzip import open as gzopen
import json
from pathlib import Path
import sys
import unittest

from causal_bars import CausalBars
from october_full_primary_native import NativePrimary, packaged
from october_full_primary_reader import DAY, FIVE, OCT, QUARTER, _admit, digest


def load_native_shard(folder, pin, build, symbol, due):
    manifest_file = folder / "day-00.partial-reader-manifest.json"
    assert digest(manifest_file) == pin, "DAY_ZERO_MANIFEST_CHANGED"
    manifest = json.loads(manifest_file.read_bytes())
    assert manifest["window"] == list(OCT)
    [shard] = manifest["shards"]
    assert shard["range_ms"] == [OCT[0], OCT[0] + DAY]
    source = folder / shard["file"]
    assert shard["file"] == "day-00.jsonl.gz"
    assert digest(source) == shard["compressed_sha256"], "DAY_ZERO_GZIP_CHANGED"
    last = {}
    expected = OCT[0]
    with gzopen(source, "rt", encoding="utf-8") as stream:
        for text in stream:
            row = json.loads(text)
            e = row["E"]
            assert e == expected
            for o in row["observations"]:
                if o["symbol"] == symbol:
                    _admit(o, e, OCT[0], manifest["sources"], last, {symbol})
                    build.observe(o)
            build.advance(e)
            if e == due:
                return build.primary(symbol, e)
            expected += FIVE
    raise AssertionError("NIGHT_DUE_CLOCK_MISSING")


class TestNativeCarry(unittest.TestCase):
    def test_warm_boundary_missing_and_no_restart_after_gap(self):
        e = OCT[0]
        s = "TESTUSDT"
        store = CausalBars(":memory:")
        try:
            def observe(t, kind="5m", values=("1", "2", "1", "2", "3", "5")):
                width = {"5m": FIVE, "15m": QUARTER, "1m": 60_000}[kind]
                adapter.observe(dict(symbol=s, kind=kind, stamp=t, visible_ms=t + width, value=values))

            def check(_, runtime, end, state):
                assert state.scope.end_ms == end, state
                by_source = store.range(s, QUARTER, e - QUARTER, e, end)
                assert by_source[0].close == 7, by_source
                return dict(reason="TEST_CALLBACK", terminal="NO_SIGNAL", actual_callbacks=1)

            adapter = NativePrimary(store, None, check)
            for t in range(e - 400 * FIVE, e, FIVE):
                observe(t)
            observe(e - QUARTER, "15m", ("6", "7", "6", "7", "3", "5"))
            for t in range(e - QUARTER, e, 60_000):
                observe(t, "1m")
            adapter.advance(e)
            self.assertEqual(adapter.primary(s, e).reason, "TEST_CALLBACK")
            self.assertEqual(adapter.primary("MISSINGUSDT", e).reason,
                             "MODEL_RPD5_CAUSAL_400_BAR_WARMUP_MISSING")
            adapter.advance(e + FIVE)
            observe(e + FIVE)
            adapter.advance(e + 2 * FIVE)
            observe(e + 2 * FIVE)
            adapter.advance(e + QUARTER)
            self.assertEqual(adapter.primary(s, e + QUARTER).reason,
                             "MODEL_RPD5_SAME_CLOCK_STATE_UNKNOWN")
            self.assertEqual(store.segment(s).open_ms, e - 400 * FIVE)
        finally:
            store.db.close()


if __name__ == "__main__":
    if len(sys.argv) == 3:
        # These are modeled archived data with 1m/15m/5m public provenance;
        # no frozen expected signal or market order is passed to the callback.
        store = CausalBars(":memory:")
        try:
            symbol, due = "NIGHTUSDT", 1790786700000
            result = load_native_shard(Path(sys.argv[1]), sys.argv[2], packaged(store), symbol, due)
            assert result.callbacks == 1, (symbol, due, result)
            print("C11_OCT_DAY_ZERO_REAL_CALLBACK", symbol, due, result)
        finally:
            store.db.close()
    else:
        unittest.main()
