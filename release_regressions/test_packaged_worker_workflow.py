"""Fail closed when a worker matrix or its package suite loses the exact artifact."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / '.github/workflows/c11-ci.yml').read_text()
SHELL = (ROOT / 'hosted_worker/run-github-replay.sh').read_text()


def job(name):
    match = re.search(r'^  ' + name + r':\n(.+?)(?=^  [a-z][a-z-]+:\n|\Z)', WORKFLOW, re.M | re.S)
    if not match:
        raise AssertionError('C11_WORKER_JOB_MISSING: ' + name)
    return match[1]


class TestPackagedWorkerGraph(unittest.TestCase):
    def test_seal_then_sibling_checked_reads(self):
        build = job('build-image')
        suite = job('packaged-worker-shards')
        matrix = job('hosted-case')
        self.assertIn(' build-only "$RUNNER_TEMP/c11-artifact"', build)
        self.assertIn('source.sha', build)
        for consumer in (suite, matrix):
            self.assertRegex(consumer, r'(?m)^    needs: build-image$')
            self.assertIn('name: c11-arm64-replay-image', consumer)
        self.assertIn(' "packaged-$SUITE_GROUP" "$RUNNER_TEMP/c11-artifact"', suite)
        self.assertIn('suite_group: [october, november, lifecycle, regression]', suite)
        collector = job('packaged-worker-tests')
        self.assertIn('needs: [build-image, packaged-worker-shards]', collector)
        self.assertIn('test "$SHARD_RESULT" = success', collector)
        self.assertIn('replay_artifact_envelope.py', SHELL)
        for group in ('october', 'november', 'lifecycle', 'regression'):
            self.assertEqual(sum(line.startswith('if [ "$2" = build ]') and
                            ('[ "$2" = packaged-' + group + ' ]') in line
                            for line in SHELL.splitlines()), 1)
        self.assertIn('C11_PACKAGED_GROUP_PASS', SHELL)
        self.assertIn('test "$(docker image inspect', SHELL)

    def test_required_result_blocks_skipped_failed_or_wrong_head(self):
        final = job('hosted-worker')
        self.assertIn('name: ARM64 full C11 Worker replay', final)
        self.assertIn('needs: [build-image, hosted-case, packaged-worker-tests, november-golden]', final)
        self.assertIn('PACKAGED_RESULT: ${{ needs.packaged-worker-tests.result }}', final)
        self.assertIn('PACKAGED_SHA: ${{ needs.packaged-worker-tests.outputs.verified_merge_sha }}', final)
        self.assertIn('test "$PACKAGED_RESULT" = success', final)
        self.assertIn('test "$BUILT_SHA" = "$PACKAGED_SHA"', final)


    def test_old_embedded_replays_replaced_only_by_required_exact_path(self):
        shard, golden, matrix, aggregate = map(job, ('november-shards', 'november-golden',
                                                      'hosted-case', 'hosted-worker'))
        self.assertIn('needs: [build-image, november-inputs]', shard)
        self.assertIn('name: c11-arm64-replay-image', shard)
        self.assertIn('run-nov-current-shard.sh', shard)
        self.assertIn('needs: [build-image, november-shards]', golden)
        self.assertIn('--exact-sha "$BUILT_SHA" --exact-image "$BUILT_IMAGE"', golden)
        self.assertIn('C11_CI_NOVEMBER_DEDICATED:', matrix)
        self.assertIn('test "$NOVEMBER_RESULT" = success', aggregate)
        self.assertIn('test "$BUILT_SHA" = "$NOVEMBER_SHA"', aggregate)
        self.assertIn('C11_CI_NOVEMBER_DEDICATED:-', SHELL)

    def test_packaged_mode_refuses_wrong_candidate_before_docker(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            artifact = root / 'artifact'
            artifact.mkdir()
            for name in ('image.tar.gz', 'image.iid', 'runtime.sha', 'source.sha',
                         'input.tgz', 'warm-input.tgz', 'SHA256SUMS'):
                (artifact / name).write_text('0' * 40 + '\n')
            result = subprocess.run(
                ['sh', str(ROOT / 'hosted_worker/run-github-replay.sh'),
                 str(root / 'scratch'), 'packaged-tests', str(artifact)],
                capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('C11_ARTIFACT_EFFECTIVE_MERGE_MISMATCH', result.stderr)
            self.assertNotIn('C11_EXACT_REPLAY_IMAGE', result.stdout)


if __name__ == '__main__':
    unittest.main()
