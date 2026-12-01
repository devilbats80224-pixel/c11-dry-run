"""Test streaming day carry, all clock accounting and anti-lookahead."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from october_full_primary_reader import DAY, FIVE, OCT, SCHEMA, Result, _trace


class Evaluator:
    def __init__(self):
        self.observations = []
        self.clocks = []

    def observe(self, observation):
        self.observations.append(observation)

    def advance(self, end):
        self.clocks.append(end)

    def primary(self, symbol, end):
        if end == OCT[0] + DAY and any(o["stamp"] < end for o in self.observations):
            return Result("NO_SIGNAL", "TEST_STATE_SURVIVED_DAY_BOUNDARY", 1)
        return Result("UNAVAILABLE", "TEST_MISSING_INPUT")


class TestTrace(unittest.TestCase):
    def run_fixture(self, change=None):
        lo = OCT[0]
        hi = lo + DAY + FIVE
        case_roster = {str(e): [] for e in range(lo, hi, FIVE)}
        for e in (lo, lo + FIVE, lo + DAY):
            case_roster[str(e)] = ["龙虾USDT"]
        row = dict(symbol="龙虾USDT", kind="usd_oi", stamp=lo + DAY - FIVE,
                   visible_ms=lo + DAY - FIVE, source="test-only", value="200")
        timeline = [dict(E=e, observations=[row] if e == lo + DAY - FIVE else [])
                    for e in range(lo, hi, FIVE)]
        first, second = timeline[:-1], timeline[-1:]
        if change is not None:
            change(first, second, row)
        evaluator, output = Evaluator(), []
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            roster = folder / "roster.json"
            roster.write_text(json.dumps(case_roster))
            roster_pin = sha256(roster.read_bytes()).hexdigest()
            m = dict(schema=SCHEMA, window=[lo, hi], eligible_sha256=roster_pin,
                     basis="MODELED_ELIGIBILITY_NOT_OPENMARKET_RECEIPTS",
                     sources={"test-only": "a" * 64}, shards=[])
            for i, rows in enumerate((first, second)):
                name = f"day-{i:02d}.jsonl.gz"
                decoded = "".join(json.dumps(x) + "\n" for x in rows).encode()
                compressed = gzip.compress(decoded, mtime=0)
                (folder / name).write_bytes(compressed)
                m["shards"].append(dict(file=name, range_ms=[lo, lo + DAY] if i == 0 else [lo + DAY, hi],
                                        compressed_sha256=sha256(compressed).hexdigest(),
                                        decoded_sha256=sha256(decoded).hexdigest()))
            manifest = json.dumps(m).encode()
            (folder / "manifest.json").write_bytes(manifest)
            stats = _trace(folder, sha256(manifest).hexdigest(), roster, evaluator, output.append,
                           (lo, hi), roster_pin, (289, 3, 1, 2))
        return stats, output, evaluator

    def test_day_carry_with_empty_roster_and_exact_trace(self):
        stats, rows, evaluator = self.run_fixture()
        self.assertEqual(evaluator.clocks, list(range(OCT[0], OCT[0] + DAY + FIVE, FIVE)))
        self.assertEqual([r["terminal"] for r in rows], ["UNAVAILABLE", "NOT_DUE", "NO_SIGNAL"])
        self.assertEqual(stats["actual_callbacks"], 1)
        self.assertEqual(stats["missing_or_unavailable"], 1)
        self.assertEqual(stats["first_unavailable_by_reason"]["TEST_MISSING_INPUT"]["E"], OCT[0])

    def test_future_bar_rejected(self):
        def change(_, __, row):
            row.update(kind="5m", value=["1", "1", "1", "1", "1", "1"])
        with self.assertRaisesRegex(ValueError, "FUTURE_OR_UNALIGNED_OBSERVATION"):
            self.run_fixture(change)

    def test_missing_clock_rejected(self):
        with self.assertRaisesRegex(ValueError, "CLOCK_GAP_OR_DUPLICATE"):
            self.run_fixture(lambda first, *_: first.pop(10))

    def test_duplicate_or_rewrite_rejected(self):
        def change(_, second, row):
            second[0]["observations"].append(dict(row, visible_ms=second[0]["E"]))
        with self.assertRaisesRegex(ValueError, "OBSERVATION_REWRITE_OR_DUPLICATE"):
            self.run_fixture(change)


if __name__ == "__main__":
    unittest.main()
