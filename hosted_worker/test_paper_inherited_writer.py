import fcntl
import os
import sys
from contextlib import nullcontext
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest
from paper_runtime import PaperState

class NativeInheritedWriter(unittest.TestCase):
    def test_native_worker_uses_existing_open_file_description(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'writer'
            q=Path(tmp)/'other'
            p.touch(mode=0o600); q.touch(mode=0o600)
            with p.open('r+b') as predecessor,p.open('r+b') as competitor,q.open('r+b') as wrong:
                with patch('paper_runtime.LOCK',p),patch('paper_runtime.private_mount'),patch('paper_runtime._exclusive_fdinfo',side_effect=lambda fd: None if fd==predecessor.fileno() or fd not in (competitor.fileno(),wrong.fileno()) else (_ for _ in ()).throw(BlockingIOError())) if sys.platform!='linux' else nullcontext():
                    with self.assertRaises(ValueError): PaperState.from_inherited_writer(predecessor.fileno())
                    fcntl.flock(predecessor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with self.assertRaises((BlockingIOError,ValueError)): PaperState.from_inherited_writer(competitor.fileno())
                    with self.assertRaises(ValueError): PaperState.from_inherited_writer(wrong.fileno())
                    state=PaperState.from_inherited_writer(predecessor.fileno())
                    predecessor.close()
                    with state:
                        state.check_locked()
                        with self.assertRaises(BlockingIOError):
                            with PaperState(require_existing=True): self.fail('second native writer')
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)

if __name__=='__main__': unittest.main()
