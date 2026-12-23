import fcntl
import os
import sys
from types import SimpleNamespace
from contextlib import nullcontext
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest
from paper_runtime import PaperState, _exclusive_fdinfo

class NativeInheritedWriter(unittest.TestCase):
    def test_native_fdinfo_kernel_whitespace_and_exact_identity(self):
        valid='lock:\t1: FLOCK  ADVISORY  WRITE 5 00:01:7349 0 EOF'
        with patch('paper_runtime.os.fstat',return_value=SimpleNamespace(
                st_dev=os.makedev(0,1),st_ino=7349)), \
             patch('paper_runtime.fcntl.fcntl',return_value=os.O_RDWR), \
             patch('paper_runtime.Path.read_text',return_value=valid) as read:
            _exclusive_fdinfo(5)
            for invalid in (
                valid.replace('WRITE','READ'), valid.replace('WRITE 5','WRITE 0'),
                valid.replace('00:01:7349','00:01:7350'), valid.replace('0 EOF','1 EOF'),
                valid+'\n'+valid, '', valid.replace('FLOCK','POSIX'),
            ):
                with self.subTest(invalid=invalid):
                    read.return_value=invalid
                    with self.assertRaisesRegex(ValueError,'C11_INHERITED_WRITER_NOT_EXCLUSIVE'):
                        _exclusive_fdinfo(5)

    def test_active_account_reservation_refuses_common_native_entry_before_writer_open(self):
        from contextlib import contextmanager
        @contextmanager
        def active(_root):
            raise PermissionError('C11_ACCOUNT_TRANSITION_RESERVATION_REFUSED')
            yield
        with patch('operational_writer_reservation.ordinary_admission',active), \
             patch('paper_runtime.private_mount'), \
             patch('paper_runtime.os.open',side_effect=AssertionError('native writer opened')) as opened:
            with self.assertRaisesRegex(PermissionError,'C11_ACCOUNT_TRANSITION_RESERVATION_REFUSED'):
                with PaperState(require_existing=True):
                    self.fail('common native entry bypassed active account reservation')
            opened.assert_not_called()

    def test_inherited_public_entry_refuses_without_real_selected_authority(self):
        with patch('paper_runtime.verify_state_file',side_effect=AssertionError('native path touched')):
            with self.assertRaisesRegex(PermissionError,'C11_ACCOUNT_TRANSITION_SELECTED_WRITER_UNAVAILABLE'):
                PaperState.from_inherited_writer(42)

    def test_native_worker_uses_existing_open_file_description(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'writer'
            q=Path(tmp)/'other'
            p.touch(mode=0o600); q.touch(mode=0o600)
            with p.open('r+b') as predecessor,p.open('r+b') as competitor,q.open('r+b') as wrong:
                with patch('paper_runtime.LOCK',p),patch('paper_runtime.private_mount'),patch('paper_runtime._exclusive_fdinfo',side_effect=lambda fd: None if fd==predecessor.fileno() or fd not in (competitor.fileno(),wrong.fileno()) else (_ for _ in ()).throw(BlockingIOError())) if sys.platform!='linux' else nullcontext():
                    with self.assertRaises(ValueError): PaperState._adopt_inherited_lock_for_proof(predecessor.fileno())
                    fcntl.flock(predecessor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with self.assertRaises((BlockingIOError,ValueError)): PaperState._adopt_inherited_lock_for_proof(competitor.fileno())
                    with self.assertRaises(ValueError): PaperState._adopt_inherited_lock_for_proof(wrong.fileno())
                    state=PaperState._adopt_inherited_lock_for_proof(predecessor.fileno())
                    predecessor.close()
                    with state:
                        state.check_locked()
                        with self.assertRaises(BlockingIOError):
                            with PaperState(require_existing=True): self.fail('second native writer')
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)

if __name__=='__main__': unittest.main()
