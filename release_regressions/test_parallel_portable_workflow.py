"""Ensure independent checks start early without weakening the final result."""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def job(text, key):
    match = re.search(r'^  ' + key + r':\n(.+?)(?=^  [a-z][a-z-]+:\n|\Z)', text, re.M | re.S)
    if match is None:
        raise ValueError('C11_PORTABLE_JOB_MISSING: ' + key)
    return match[1]


class PortableWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = (ROOT/'.github/workflows/c11-ci.yml').read_text(encoding='utf-8')

    def test_worker_tests_start_without_replay_or_mac_prerequisite(self):
        early = job(self.workflow, 'portable-eager')
        self.assertNotRegex(early, r'(?m)^    (?:needs|if):')
        for step in ('Lint repository source', 'Check Python types', 'Run portable regression tests',
                     'Run offline OI20 handoff and native Freqtrade together',
                     'Test proposed C11 fallback code in native Freqtrade'):
            self.assertIn('- name: '+step, early)

    def test_legacy_required_result_keeps_eager_mac_and_exact_native_checks(self):
        final = job(self.workflow, 'portable-checks')
        self.assertIn('name: Portable checks (no full Worker replay)', final)
        self.assertIn('needs: [portable-eager, hosted-worker, macos-native-signature]', final)
        self.assertIn('PORTABLE_RESULT: ${{ needs.portable-eager.result }}', final)
        self.assertIn('MAC_RESULT: ${{ needs.macos-native-signature.result }}', final)
        self.assertIn('HOSTED_WORKER_RESULT: ${{ needs.hosted-worker.result }}', final)
        self.assertIn('HOSTED_VERIFIED_MERGE_SHA: ${{ needs.hosted-worker.outputs.verified_merge_sha }}', final)
        self.assertIn('run: python3 -I -B release_regressions/check_pr_scope.py', final)
        self.assertIn('[ "$PORTABLE_RESULT" != success ] || [ "$MAC_RESULT" != success ]', final)
        self.assertIn('exit 1', final)


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(PortableWorkflow)
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
