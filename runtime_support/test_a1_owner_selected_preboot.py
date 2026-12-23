from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from release_regressions.package_a1_fresh_boot import build


class PrebootPackage(unittest.TestCase):
    def test_exact_zipapp_has_fixed_owner_entry_and_rejects_unscoped_epoch(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'a1-fresh-supervise.pyz'
            build(path,supervisor=True)
            with ZipFile(path) as bundle:
                names=bundle.namelist()
                for name in ('selected_preboot','public_signature','selected_capsule','daemon_inventory'):
                    self.assertEqual(names.count('runtime_support/paper/a1_owner_'+name+'.py'),1)
                self.assertIn(b'--prepare-native-epoch',bundle.read('__main__.py'))
            result=subprocess.run([sys.executable,'-I','-B',str(path),'--prepare-native-epoch',
                                   '--verify-operational-selected-preboot','../other'],
                                  stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
            self.assertEqual(result.returncode,2)
            self.assertIn(b'C11_A1_INSTALL_BRIDGE_REFUSED',result.stderr)
            self.assertEqual(result.stdout,b'')
