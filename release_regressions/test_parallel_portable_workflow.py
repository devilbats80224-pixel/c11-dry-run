"""Ensure independent checks start early without weakening the final result."""
from pathlib import Path
import re
import subprocess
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
        self.assertNotRegex(early, r'(?m)^    needs:')
        for guard in re.findall(r'(?m)^    if: (.+)$', early):
            self.assertEqual(guard, "github.event_name != 'workflow_dispatch' || !inputs.release_focus")
        for step in ('Lint repository source', 'Check Python types', 'Run portable regression tests',
                     'Run offline OI20 handoff and native Freqtrade together',
                     'Test proposed C11 fallback code in native Freqtrade'):
            self.assertIn('- name: '+step, early)

    def test_expensive_history_cases_are_listed_before_light_warm_cases(self):
        matrix = job(self.workflow, 'hosted-case')
        cases = re.search(r'(?m)^ +case: \[([^\n]+)\]$', matrix)
        self.assertIsNotNone(cases)
        listed = cases[1].split(', ')
        self.assertEqual(len(listed), len(set(listed)))
        heavy = ('unseeded-on-demand','cached-stale','auto-stale',
                 'pinned-remote-stale','background-blank','prepared-blank')
        for case in heavy:
            with self.subTest(case=case):
                self.assertLess(listed.index(case), listed.index('warm-ready-basis'))

    def test_legacy_required_result_keeps_eager_mac_and_exact_native_checks(self):
        final = job(self.workflow, 'portable-checks')
        self.assertIn('name: Portable checks (no full Worker replay)', final)
        self.assertIn('needs: [portable-eager, hosted-worker, macos-native-signature]', final)
        self.assertIn('PORTABLE_RESULT: ${{ needs.portable-eager.result }}', final)
        self.assertIn('MAC_RESULT: ${{ needs.macos-native-signature.result }}', final)
        self.assertIn('HOSTED_WORKER_RESULT: ${{ needs.hosted-worker.result }}', final)
        self.assertIn('HOSTED_VERIFIED_MERGE_SHA: ${{ needs.hosted-worker.outputs.verified_merge_sha }}', final)
        self.assertIn('run: python3 -I -B release_regressions/check_pr_scope.py', final)
        self.assertIn('PORTABLE_SHA: ${{ needs.portable-eager.outputs.merge_sha }}', final)
        self.assertIn('MAC_SHA: ${{ needs.macos-native-signature.outputs.merge_sha }}', final)
        condition = re.search(r'(?m)^          if (.+); then$', final)
        self.assertIsNotNone(condition)
        assert condition is not None
        shell = 'if ' + condition[1] + '; then exit 1; fi'
        env = {'GITHUB_SHA':'current', 'PORTABLE_RESULT':'success', 'MAC_RESULT':'success',
               'PORTABLE_SHA':'current', 'MAC_SHA':'current'}
        self.assertEqual(subprocess.run(['/bin/sh','-c',shell],env=env,check=False).returncode,0)
        for key in ('PORTABLE_RESULT','MAC_RESULT','PORTABLE_SHA','MAC_SHA'):
            for wrong in ('','stale','failure'):
                with self.subTest(key=key,wrong=wrong):
                    result = subprocess.run(['/bin/sh','-c',shell],env=env|{key:wrong},check=False)
                    self.assertNotEqual(result.returncode,0)
        self.assertIn('exit 1', final)


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(PortableWorkflow)
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
