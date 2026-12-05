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
                gate_mode(self.exact, changed, 'success', 'success', self.all_red)
        with self.assertRaises(ValueError):
            gate_mode(self.exact, self.exact, 'failure', 'success', self.all_red)
        with self.assertRaises(ValueError):
            gate_mode(self.exact, self.exact, 'success', 'success', ('failure',))
        with self.assertRaises(ValueError):
            gate_mode(self.exact,self.exact,'success','success',self.all_red,'skipped')
        self.assertEqual(gate_mode(self.exact,self.exact,'success','success',self.all_red),
                         'verified-snapshot')
        self.assertEqual(gate_mode(self.exact,'','success','success',('success',)),
                         'fresh')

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

    def test_missing_or_reused_old_checks_can_never_seed_new_reuse(self):
        jobs = [dict(name=n, status='completed', conclusion='success') for n in self.names]
        check_old_cases(jobs, self.cases)
        for bad in (jobs[:-1], jobs + jobs[-1:], [dict(j, conclusion='skipped') for j in jobs]):
            with self.assertRaises(ValueError):
                check_old_cases(bad, self.cases)


if __name__ == '__main__':
    unittest.main()
