import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from patch_packaged_entry import derive, PUBLISHER, SUPERVISOR, IMPORT

class PackagedEntryFixture(unittest.TestCase):
    def test_changes_only_wiring_and_repins_the_child(self):
        with TemporaryDirectory() as t:
            b=Path(t)/"source"; d=Path(t)/"out"
            b.mkdir();d.mkdir()
            sketch=(IMPORT+"\nUNCHANGED=60\n").encode()
            expected=sha256(sketch).hexdigest()
            supervisor=f"pin = '{expected}'\n".encode()
            (b/PUBLISHER).write_bytes(sketch);(b/SUPERVISOR).write_bytes(supervisor)
            pin=sha256(supervisor).hexdigest()
            with self.assertRaisesRegex(ValueError,"REVIEWED_BASE_CONTENT_MISMATCH"):
                derive(b,d,"not the right pin",pin)
            self.assertFalse(list(d.iterdir()))
            derive(b,d,expected,pin)
            raw=(d/PUBLISHER).read_bytes()
            self.assertIn(b"evaluate_observation",raw)
            self.assertTrue(raw.endswith(b"\nUNCHANGED=60\n"))
            self.assertIn(sha256(raw).hexdigest().encode(),(d/SUPERVISOR).read_bytes())
            self.assertEqual((b/PUBLISHER).read_bytes(),sketch)
