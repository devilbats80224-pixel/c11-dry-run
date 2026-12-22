import hashlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from runtime_support.paper.a1_external_recovery_receiver import FRAME_END,retain_archive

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
                        retain_archive(f,io.BytesIO(supplied+FRAME_END),**(config|scope))
                    self.assertEqual(list(p.iterdir()),[])
                self.assertFalse(retain_archive(f,io.BytesIO(data+FRAME_END),**config)['activation_authorized'])
                with self.assertRaises(FileExistsError):retain_archive(f,io.BytesIO(data+FRAME_END),**config)
                a,=p.iterdir();self.assertEqual(a.read_bytes(),data)
            finally:os.close(f)

    def test_unapproved_usb_refuses_before_read_or_write(self):
        from unittest.mock import patch
        import plistlib
        from runtime_support.paper.a1_external_recovery_receiver import retain_verified_archive
        with tempfile.TemporaryDirectory() as tmp:
            destination=Path(tmp);f=os.open(destination,os.O_RDONLY|os.O_DIRECTORY)
            class NoRead:
                def read(self,*_): raise AssertionError('private input touched')
            try:
                checked=dict(MountPoint='/Volumes/CaseFixture',VolumeUUID='BBBBBBBB-BBBB-BBBB-BBBB-BBBBBBBBBBBB',
                             Internal=False,BusProtocol='USB')
                with patch('subprocess.check_output',return_value=plistlib.dumps(checked)):
                    with self.assertRaisesRegex(PermissionError,'PAPER_EXTERNAL_RECOVERY_DEVICE_REFUSED'):
                        retain_verified_archive(f,NoRead(),approved_mount='/Volumes/CaseFixture',
                            approved_uuid='AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA',
                            epoch='a'*32,sha256='f'*64,expected_bytes=4)
                self.assertEqual(list(destination.iterdir()),[])
            finally:os.close(f)

if __name__=='__main__':unittest.main()
