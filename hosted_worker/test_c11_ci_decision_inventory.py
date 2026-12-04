import unittest

from c11_ci_decision_inventory import impact, SUITES


class Plan(unittest.TestCase):
    def test_documentation_change_does_not_request_replay(self):
        out=impact(['docs/version-records/record.md'])
        self.assertEqual(out['fresh'], ['version_record'])
        self.assertEqual(set(out['snapshot_candidates']),set(SUITES)-{'version_record','release_activation'})

    def test_actual_native_source_change_invalidates_all_matching_evidence(self):
        result=impact(['hosted_worker/source/c11_worker/new_strategy.py'])
        for suite in ('portable','package','packaged_worker','historical_routes'):
            self.assertIn(suite,result['fresh'])
        self.assertIn('release_activation',result['never_reuse'])

    def test_runtime_runner_or_workflow_change_is_not_a_cache_hit(self):
        for path in ('hosted_worker/run-github-replay.sh','.github/workflows/c11-ci.yml','unclassified/new.py'):
            self.assertEqual(set(impact([path])['fresh']),set(SUITES))
        self.assertEqual(impact(['release_regressions/macos/sign-current-policy.swift'])['fresh'],
                         ['mac_native','portable','version_record'])

    def test_output_candidates_are_not_verified_until_independent_pin_proof(self):
        result=impact([])
        self.assertEqual(result['verified_reuse'],[])
        self.assertIn('mac_native',result['snapshot_candidates'])
        self.assertIn('release_activation',result['never_reuse'])
