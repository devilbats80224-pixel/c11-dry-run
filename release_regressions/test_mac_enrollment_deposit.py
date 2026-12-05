import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mac_enrollment_deposit import FixedDirectories, deposit_reviewed_bytes

OPS=(('verify-pinned-signature',b'verifier',0o555),('standing.json',b'paper',0o444),
     ('enrollment.json',b'marker',0o444))


class Deposit(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.binaries=self.root/'bin'
        self.binaries.mkdir(mode=0o700)
        self.fds=[os.open(p,os.O_RDONLY|os.O_DIRECTORY) for p in (self.root,self.binaries)]
        self.addCleanup(lambda: [os.close(fd) for fd in self.fds])
        self.dirs=FixedDirectories(*self.fds,os.getuid())

    def test_existing_record_no_overwrite(self):
        prior=self.root/'standing.json'
        prior.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            deposit_reviewed_bytes(self.dirs,OPS)
        self.assertEqual(prior.read_bytes(),b'existing')
        self.assertFalse((self.root/'enrollment.json').exists())

    def test_new_fake_scope_cannot_change_deposit_order(self):
        with self.assertRaises(PermissionError):
            deposit_reviewed_bytes(self.dirs,OPS[::-1])
        self.assertFalse((self.root/'enrollment.json').exists())

    def test_mid_commit_error_removes_own_files_and_no_marker(self):
        link=os.link
        def fail(src,dst,**kw):
            if dst=='standing.json':
                raise OSError('simulated admin disk failure')
            return link(src,dst,**kw)
        with patch('mac_enrollment_deposit.os.link',side_effect=fail), self.assertRaises(OSError):
            deposit_reviewed_bytes(self.dirs,OPS)
        self.assertEqual(list(self.root.iterdir()),[self.binaries])
        self.assertEqual(list(self.binaries.iterdir()),[])

    def test_disposable_directory_full_success(self):
        self.assertTrue(deposit_reviewed_bytes(self.dirs,OPS))
        self.assertEqual((self.root/'enrollment.json').read_bytes(),b'marker')
        self.assertEqual((self.binaries/'verify-pinned-signature').stat().st_mode & 0o777,0o555)


if __name__=='__main__':
    unittest.main()
