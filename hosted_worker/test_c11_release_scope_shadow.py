import subprocess
import tempfile
import unittest
from pathlib import Path

from c11_doc_fast_proof import classify_protected_tip


class MergedNotesCannotBecomeReleases(unittest.TestCase):
    def test_two_notes_keep_original_release_but_runtime_change_does_not(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*args):
                return subprocess.check_output(['git', '-C',d,*args],stderr=subprocess.PIPE)
            git('init','-q')
            git('config','user.name','Test')
            git('config','user.email','test@example.invalid')
            def commit():
                git('add','.')
                git('commit','-qm','test commit')
                return git('rev-parse','HEAD').decode().strip()
            path=Path(d)
            (path/'strategy.py').write_text('initial\n')
            base=commit()
            notes=path/'docs/version-records'
            notes.mkdir(parents=True)
            def note(name,parent):
                (notes/name).write_text(f'# Test\n## 基於哪一版\n{parent}\n'
                    '## 改了什麼\nUpdated documentation only.\n'
                    '## 解決了什麼\nRecords a verifiable explanation.\n'
                    '## 尚未解決或未驗證\nNo executable release is claimed.\n'
                    '## 保留項目與驗證\nAll runtime files remain unchanged.\n')
            note('one.md',base)
            one=commit()
            note('two.md',one)
            two=commit()
            self.assertEqual(classify_protected_tip(base,two,git=git),
                {'source':base,'tip':two,'notes':2,'activation_authorized':False})
            (path/'strategy.py').write_text('changed\n')
            three=commit()
            with self.assertRaisesRegex(ValueError,'ONLY_ONE_NEW_VERSION_NOTE'):
                classify_protected_tip(base,three,git=git)
            git('reset','--hard',two)
            (notes/'one.md').write_text('rewritten trusted proof\n')
            four=commit()
            with self.assertRaisesRegex(ValueError,'ONLY_ONE_NEW_VERSION_NOTE'):
                classify_protected_tip(base,four,git=git)
