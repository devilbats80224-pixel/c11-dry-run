import unittest
from pathlib import Path

from c11_archival_reuse import MARKERS, checked_october, checked_rows


class ArchiveEvidence(unittest.TestCase):
    def test_require_both_unique_and_same_partition(self):
        log=''.join(f'2026-12-05T00:00:00Z {name} {{"partition": 3}}\n' for name in MARKERS)
        checked_rows(log,3)
        for bad in (log+log,log.splitlines()[0],log.replace('"partition": 3','"partition": 2')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                checked_rows(bad,3)

    def test_october_actual_callback_count(self):
        good="2026-12-05T00:00:00Z C11_OCT_DAY_ZERO_INDEPENDENT_TRACE_COUNTS {'NOT_DUE': 3024} 700\n"
        checked_october(good)
        for bad in (good+good,good.replace('700','0'),good.replace('700','1504')):
            with self.assertRaises(ValueError):
                checked_october(bad)

    def test_pr_gate_does_not_start_history_on_missing_proof(self):
        workflow=(Path(__file__).resolve().parents[1]/'.github/workflows/c11-ci.yml').read_text()
        self.assertIn("needs.archival-market-proof.result == 'success'",workflow)
        self.assertIn('test "$GITHUB_SHA" = "$C11_ARCHIVED_MARKET_SHA"',workflow)
        self.assertIn('test "$ARCHIVED_SHA" = "$GITHUB_SHA"',workflow)


if __name__=='__main__':
    unittest.main()


class HistoricalFreshAnchor(unittest.TestCase):
    def test_latest_merged_receipt_cannot_replace_pinned_fresh_evidence(self):
        from c11_archival_reuse import FRESH_ANCHOR, FRESH_RUN, anchor_through_protected_lineage
        self.assertEqual(anchor_through_protected_lineage(FRESH_ANCHOR,{'baseline_run':FRESH_RUN}),
                         {'baseline_run':FRESH_RUN})
        with self.assertRaises(ValueError):
            anchor_through_protected_lineage(FRESH_ANCHOR,{'baseline_run':111})
