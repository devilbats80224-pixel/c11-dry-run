import unittest

from c11_formal_reuse import check_old_cases, compare_replay_scope, gate_mode


class FormalReuse(unittest.TestCase):
    exact = 'e' * 40
    old = 'd' * 40
    all_red = ('skipped',)
    cases = ('package-entry', 'warm')
    names = ('Build one disabled ARM64 C11 artifact',
             'C11 replay (package-entry)', 'C11 replay (warm)')

    def test_requires_fresh_exact_check_and_a_clean_trusted_snapshot_branch(self):
        for changed in (self.old, '', self.exact + 'x'):
            with self.assertRaises(ValueError):
                gate_mode(self.exact, changed, 'success', 'success', self.all_red, self.exact)
        with self.assertRaises(ValueError):
            gate_mode(self.exact, self.exact, 'failure', 'success', self.all_red, self.exact)
        with self.assertRaises(ValueError):
            gate_mode(self.exact, self.exact, 'success', 'success', ('failure',), self.exact)
        with self.assertRaises(ValueError):
            gate_mode(self.exact,self.exact,'success','success',self.all_red,'skipped')
        self.assertEqual(gate_mode(self.exact,self.exact,'success','success',self.all_red,self.exact),
                         'verified-snapshot')
        self.assertEqual(gate_mode(self.exact,'','success','success',('success',),''),
                         'fresh')

    def test_successive_snapshot_changes_keep_the_same_fresh_anchor(self):
        from c11_formal_reuse import fresh_anchor
        from unittest.mock import patch
        one, two, three, root = ('1'*40, '2'*40, '3'*40, '4'*40)
        def scope(parent, child):
            if child==one:
                raise ValueError('C11_DOC_FAST_FORMAL_SCOPE_NOT_CLOSED')
            return {'changed_note':'a'}
        with patch('c11_formal_reuse.run',return_value=('\n'.join([three,two,one,root])+'\n').encode()), \
             patch('c11_formal_reuse.git_scope',side_effect=scope) as checked:
            self.assertEqual(fresh_anchor(three),(one,2))
            self.assertEqual([c.args for c in checked.call_args_list],[(two,three),(one,two),(root,one)])

    def test_changed_or_malformed_evidence_is_not_silently_skipped(self):
        from c11_formal_reuse import fresh_anchor
        from unittest.mock import patch
        tip,older='1'*40,'2'*40
        with patch('c11_formal_reuse.run',return_value=(tip+'\n'+older+'\n').encode()), \
             patch('c11_formal_reuse.git_scope',side_effect=ValueError('corrupt tree')):
            with self.assertRaisesRegex(ValueError,'corrupt tree'):
                fresh_anchor(tip)

    def test_reuse_does_not_treat_merged_side_branch_as_the_anchor(self):
        from c11_doc_fast_proof import review_remote_base
        from unittest.mock import patch
        tip,other='1'*40,'2'*40
        with patch('c11_doc_fast_proof.run', return_value=(tip+'\n'+'3'*40+'\n').encode()), \
             patch('c11_doc_fast_proof.gh',return_value={'protected':True,'commit':{'sha':tip}}) as api:
            with self.assertRaisesRegex(ValueError,'NOT_PROTECTED_ANCESTOR'):
                review_remote_base(other,protected_tip=tip)
            api.assert_called_once_with('branches/main')

    def test_a_portable_program_change_keeps_only_unaffected_worker_evidence(self):
        doc=b'docs/version-records/portable-real-code.md'
        code=b'release_regressions/public_freqtrade_replay.py'
        for changes in ([(b'A',doc),(b'M',code)],[(b'A',doc)]):
            self.assertEqual(compare_replay_scope(changes),doc)
        for changes in ([(b'A',doc),(b'M',b'hosted_worker/source/c11_worker/native_worker.py')],
                        [(b'A',doc),(b'M',b'.github/workflows/c11-ci.yml')],
                        [(b'A',doc),(b'D',code)], [(b'A',doc),(b'M',code),(b'M',b'unknown')]):
            with self.assertRaises(ValueError):
                compare_replay_scope(changes)

    def test_only_independent_host_issuer_files_can_reuse_strategy_results(self):
        note=(b'A',b'docs/version-records/issuer-patch.md')
        host=(b'M',b'release_regressions/mac_protected_issuer_entry.py')
        test=(b'M',b'release_regressions/test_mac_protected_issuer_entry.py')
        self.assertEqual(compare_replay_scope([note,host,test]),note[1])
        for path in (b'hosted_worker/source/c11_worker/native_worker.py',
                     b'hosted_worker/run-github-replay.sh',
                     b'hosted_worker/fixtures/night-oct-causal.json',
                     b'release_regressions/launcher_policy_relay.py',
                     b'release_regressions/test_docker_policy_attach.py',
                     b'.github/workflows/c11-ci.yml'):
            with self.subTest(path=path),self.assertRaisesRegex(ValueError,'SCOPE_NOT_CLOSED'):
                compare_replay_scope([note,host,(b'M',path)])
        with self.assertRaises(ValueError):
            compare_replay_scope([note,(b'D',host[1])])

    def test_only_docker_host_planner_and_its_fresh_tests_can_reuse_worker_evidence(self):
        note=(b'A',b'docs/version-records/paper-host-only.md')
        host=(b'M',b'release_regressions/paper_docker_handoff.py')
        test=(b'M',b'release_regressions/test_paper_docker_handoff.py')
        self.assertEqual(compare_replay_scope([note,host,test]),note[1])
        for extra in ((b'M',b'hosted_worker/source/c11_owned_modules/release_stage.py'),
                      (b'M',b'hosted_worker/test_paper_docker_native_lock.py'),
                      (b'M',b'release_regressions/check_effective_launch.py'),
                      (b'M',b'.github/workflows/c11-ci.yml')):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError,'SCOPE_NOT_CLOSED'):
                compare_replay_scope([note,host,extra])
        from pathlib import Path
        workflow=(Path(__file__).resolve().parents[1]/'.github/workflows/c11-ci.yml').read_text()
        step=workflow.split('      - name: Verify two paper Docker handoff plans without extra Mac signature',1)[1]
        step=step.split('      - name:',1)[0]
        self.assertNotIn('if:',step)
        self.assertIn('unittest -v release_regressions/test_paper_docker_handoff.py',step)

    def test_portable_work_starts_without_waiting_for_arm_and_cannot_be_skipped(self):
        from pathlib import Path
        wf=(Path(__file__).resolve().parents[1]/'.github/workflows/c11-ci.yml').read_text()
        early=wf.split('  portable-eager:\n',1)[1].split('  portable-checks:\n',1)[0]
        self.assertNotIn('needs:',early)
        self.assertIn('Run offline OI20 handoff and native Freqtrade together',early)
        required=wf.split('  portable-checks:\n',1)[1].split('  verified-snapshot:\n',1)[0]
        self.assertIn('needs: [portable-eager, hosted-worker, macos-native-signature]',required)
        self.assertIn('test "$PORTABLE_RESULT" = success',required)
        self.assertIn('test "$PORTABLE_SHA" = "$GITHUB_SHA"',required)
        self.assertIn('test "$MAC_RESULT" = success',required)
        self.assertIn('test "$MAC_SHA" = "$GITHUB_SHA"',required)
        self.assertIn('Block runtime changes without native Worker evidence',required)

    def test_same_runner_boot_receipt_after_real_entry_pass(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        wf=(root/'.github/workflows/c11-ci.yml').read_text()
        build=wf.split('  build-image:\n',1)[1].split('  hosted-case:\n',1)[0]
        self.assertIn('startup_sha: ${{ steps.local_startup.outputs.startup_sha }}',build)
        self.assertLess(build.index('standing-handoff "$RUNNER_TEMP/c11-artifact"'),
                        build.index('echo "startup_sha=$REUSE_SHA"'))
        sh=(root/'hosted_worker/run-github-replay.sh').read_text()
        self.assertLess(sh.index('replay_artifact_envelope.py'),
                        sh.index('if ! docker image inspect "$image"'))
        with self.assertRaises(ValueError):
            gate_mode(self.exact,self.exact,'success','success',self.all_red,self.old)

    def test_split_suite_reuses_one_exact_archive_but_is_still_required(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[1]
        wf=(root/'.github/workflows/c11-ci.yml').read_text()
        builder=wf.split('  build-image:\n',1)[1].split('  archival-market-proof:\n',1)[0]
        package=wf.split('  packaged-proof:\n',1)[1].split('  hosted-case:\n',1)[0]
        matrix=wf.split('  hosted-case:\n',1)[1].split('  hosted-worker:\n',1)[0]
        required=wf.split('  hosted-worker:\n',1)[1]
        self.assertIn(' build-only "$RUNNER_TEMP/c11-artifact"',builder)
        self.assertIn(' build-proof "$RUNNER_TEMP/c11-artifact"',package)
        self.assertNotIn('packaged-proof',matrix)
        self.assertIn('packaged-proof, hosted-case',required)
        self.assertIn('test "$PACKAGED_RESULT" = success',required)
        self.assertIn('test "$PACKAGED_RESULT" = skipped',required)
        self.assertIn('test "$GITHUB_SHA" = "$(cat "$RUNNER_TEMP/c11-artifact/source.sha")"',package)

    def test_missing_snapshot_fails_without_slow_fallback_or_private_logs(self):
        from c11_formal_reuse import SnapshotRequired, approved_snapshot_or_stop
        from subprocess import CalledProcessError
        from unittest.mock import Mock, patch
        from c11_formal_reuse import main
        self.assertEqual(approved_snapshot_or_stop(lambda:42),42)
        for exc, outcome in (
                (ValueError('C11_DOC_FAST_FORMAL_FRESH_PACKAGED_SUITE_MISSING'),'FRESH_PACKAGED_SUITE_MISSING'),
                (CalledProcessError(3,'not-for-case-report'),'CalledProcessError')):
            proof=Mock(side_effect=exc)
            with self.subTest(outcome=outcome), self.assertRaisesRegex(SnapshotRequired,outcome):
                approved_snapshot_or_stop(proof)
            proof.assert_called_once()
        with patch('sys.argv',['plan.py','plan',self.exact]), patch(
                'c11_formal_reuse.plan',side_effect=SnapshotRequired('missing')), patch('builtins.print') as log:
            with self.assertRaises(SystemExit) as failure:
                main()
            self.assertEqual(failure.exception.code,1)
            self.assertIn('No repeated strategy tests started',log.call_args.args[0])

    def test_recent_pr_list_fallback_does_not_accept_wrong_merge(self):
        from c11_doc_fast_proof import REPO, find_exact_merged_pr
        row=dict(number=214,merge_commit_sha=self.old,merged_at="today",
                 base=dict(ref="main",repo=dict(full_name=REPO)))
        def get(path):
            if path.startswith("commits/"):
                return []
            self.assertIn("state=closed&base=main",path)
            return [row]
        self.assertEqual(find_exact_merged_pr(self.old,api=get)["number"],214)
        with self.assertRaisesRegex(ValueError,"MERGE_NOT_PROVED"):
            find_exact_merged_pr(self.exact,api=get)

    def test_missing_or_reused_old_checks_can_never_seed_new_reuse(self):
        jobs = [dict(name=n, status='completed', conclusion='success') for n in self.names]
        check_old_cases(jobs, self.cases)
        for bad in (jobs[:-1], jobs + jobs[-1:], [dict(j, conclusion='skipped') for j in jobs]):
            with self.assertRaises(ValueError):
                check_old_cases(bad, self.cases)


if __name__ == '__main__':
    unittest.main()
