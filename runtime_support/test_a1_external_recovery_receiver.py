import hashlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from runtime_support.paper.a1_external_recovery_receiver import retain_archive

class ExternalRecovery(unittest.TestCase):
    def test_hash_bound_atomic_and_never_replaces_or_keeps_partials(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);f=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
            try:
                info=p.stat();data=b'synthetic paper archive only'
                config=dict(mount_identity=(info.st_dev,info.st_ino),epoch='a'*32,
                            sha256=hashlib.sha256(data).hexdigest(),expected_bytes=len(data))
                for supplied,scope in ((data+b'x',{}),(b'x',{}),(data,dict(sha256='0'*64)),
                                       (data,dict(mount_identity=(info.st_dev,info.st_ino+1)))):
                    with self.subTest(scope=scope),self.assertRaises(PermissionError):
                        retain_archive(f,io.BytesIO(supplied),**(config|scope))
                    self.assertEqual(list(p.iterdir()),[])
                self.assertFalse(retain_archive(f,io.BytesIO(data),**config)['activation_authorized'])
                with self.assertRaises(FileExistsError):retain_archive(f,io.BytesIO(data),**config)
                a,=p.iterdir();self.assertEqual(a.read_bytes(),data)
            finally:os.close(f)

if __name__=='__main__':unittest.main()
