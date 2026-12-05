"""The exact snapshot may only replace identical, independently run checks."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parent
HELPER = ROOT / 'exact_launch_snapshot.sh'
CANDIDATE = 'a' * 40
DIGEST = 'b' * 64


class ExactLaunchSnapshot(unittest.TestCase):
    def check(self, mode='warm', supplied=None, candidate=CANDIDATE, digest=DIGEST):
        if supplied is None:
            supplied = CANDIDATE + ':' + DIGEST
        return subprocess.run(
            ['sh', '-ec', '. "$1"; package_launch_check "$2" "$3" "$4" "$5"',
             '_', str(HELPER), mode, supplied, candidate, digest],
            capture_output=True, text=True, timeout=5)

    def test_identical_envelope_and_merge_reuse(self):
        out=self.check()
        self.assertEqual((out.returncode,out.stdout.strip()),(0,'reuse'))

    def test_stale_wrong_or_forged_proof_refuses(self):
        for proof in ('a'*40+':'+ 'd'*64, 'c'*40+':'+DIGEST, 'a'*40+':'+DIGEST+'x'):
            with self.subTest(proof=proof):
                out=self.check(supplied=proof)
                self.assertEqual(out.returncode,1)
                self.assertIn('C11_EXACT_LAUNCH_SNAPSHOT_MISMATCH',out.stderr)

    def test_real_workflow_producer_and_all_three_consumer_routes(self):
        workflow=(ROOT.parent/'.github/workflows/c11-ci.yml').read_text()
        script=(ROOT/'run-github-replay.sh').read_text()
        self.assertIn('launch_snapshot: ${{ steps.exact_commit.outputs.launch_snapshot }}',workflow)
        self.assertLess(workflow.index('Build and seal the exact package once'),
                        workflow.index('echo "launch_snapshot=$exact:$manifest"'))
        self.assertEqual(workflow.count('C11_LAUNCH_SNAPSHOT: ${{ needs.build-image.outputs.launch_snapshot }}'),3)
        self.assertEqual(workflow.count('test -n "$C11_LAUNCH_SNAPSHOT"'),3)
        self.assertLess(script.index('replay_artifact_envelope.py'),
                        script.index('launch_mode=$(package_launch_check'))
        self.assertLess(script.index('docker image inspect --format'),
                        script.index('launch_mode=$(package_launch_check'))
        self.assertEqual(script.count("grep -Fx 'C11_NO_NEW_BAKED_OWNER_AUTHORIZATION_NO_OPERATIONAL_ENTRY'"),1)

    def test_builder_and_local_runs_do_not_reuse(self):
        for kwargs in ({'mode':'build-only'},{'mode':'standing-handoff'},{'supplied':''}):
            with self.subTest(kwargs=kwargs):
                out=self.check(**kwargs)
                self.assertEqual((out.returncode,out.stdout.strip()),(0,'fresh'))

if __name__ == '__main__':
    unittest.main()
