import unittest

from c11_hist_replay_change_audit import describe


class ImpactAudit(unittest.TestCase):
    def test_transitive_change_is_not_ignored(self):
        before={'case.py':b'from mid import y','mid.py':b'import core','core.py':b'x=1'}
        now=before|{'core.py':b'x=2','unused.py':b'x=3'}
        result=describe(before,now,'case')
        self.assertEqual(result['changed_direct_or_transitive_sources'],['core.py'])
        self.assertFalse(result['authorizes_history_reuse'])

    def test_new_entry_is_not_misrepresented_as_unchanged(self):
        result=describe({}, {'case.py':b'import something'},'case')
        self.assertEqual(result['changed_direct_or_transitive_sources'],['case.py'])
        self.assertEqual(result['unresolved'],['missing_or_ambiguous_entry:case'])
        self.assertFalse(result['authorizes_history_reuse'])

    def test_dynamic_and_ambiguous_are_uncertain(self):
        files={'case.py':b'import sibling; exec("import absent")',
               'a/sibling.py':b'x=1','b/sibling.py':b'x=2'}
        result=describe(files,files,'case')
        self.assertEqual(result['unresolved'],['ambiguous:sibling','dynamic:case.py'])
        self.assertFalse(result['authorizes_history_reuse'])


if __name__=='__main__':
    unittest.main()
