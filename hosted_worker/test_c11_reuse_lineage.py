"""Protect reuse across two small changes, never across unproved runtime changes."""
import unittest
from c11_formal_reuse import find_fresh_baseline
from c11_doc_fast_proof import need

A, B, C, D = [x * 40 for x in "abcd"]
PARENTS = {C: B, B: A}


def review(rev, tip):
    assert tip == C
    need(rev in (A, B, C), "TEST_NO_GREEN_REQUIRED_CHECKS")
    return {"base": rev}


class ReuseLineage(unittest.TestCase):
    def test_two_closed_scope_merges_keep_a_real_full_source(self):
        transitions = []
        found = find_fresh_baseline(
            C, review=review, is_fresh=lambda r: r["base"] == A, parent=PARENTS.__getitem__,
            prove_unchanged=lambda before, after: transitions.append((before, after)))
        self.assertEqual(found, ({"base": A}, 2))
        self.assertEqual(transitions, [(B, C), (A, B)])

    def test_material_intervening_change_terminates_reuse_even_if_reverted(self):
        def prove(before, after):
            need((before, after) != (A, B), "TEST_RUNTIME_PATH_CHANGED")
        with self.assertRaisesRegex(ValueError, "TEST_RUNTIME_PATH_CHANGED"):
            find_fresh_baseline(C, review=review, is_fresh=lambda r: r["base"] == A,
                                parent=PARENTS.__getitem__, prove_unchanged=prove)

    def test_unauthenticated_hop_cannot_be_crossed(self):
        def unverified(rev, tip):
            need(rev != B, "TEST_NO_GREEN_REQUIRED_CHECKS")
            return review(rev, tip)
        with self.assertRaisesRegex(ValueError, "TEST_NO_GREEN_REQUIRED_CHECKS"):
            find_fresh_baseline(C, review=unverified, is_fresh=lambda r: r["base"] == A,
                                parent=PARENTS.__getitem__, prove_unchanged=lambda *_: None)

    def test_no_independent_fresh_evidence_falls_back(self):
        with self.assertRaisesRegex(ValueError, "FORMAL_LINEAGE_NO_FRESH_PROOF"):
            find_fresh_baseline(C, review=review, is_fresh=lambda _: False,
                                parent=PARENTS.__getitem__, prove_unchanged=lambda *_: None,
                                max_hops=2)


if __name__ == "__main__":
    unittest.main()
