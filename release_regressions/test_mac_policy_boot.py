"""Bootstrap tests use only a protected temporary directory and public fixtures."""
import os
from pathlib import Path
import tempfile
import unittest

from launcher_policy_relay import frame
from mac_policy_boot import parse_enrollment, read_enrollment


class TestMacPolicyBootstrap(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(schema='C11_MAC_PAPER_ENROLLMENT_V1', client_uid=501,
                        release_pin='a'*64, policy_pin='b'*64,
                        verifier_sha256='c'*64, signer_sha256='d'*64)

    def test_enrollment_requires_two_pins_not_version_or_caller_inputs(self):
        self.assertEqual(parse_enrollment(frame(self.cfg))['client_uid'], 501)
        for kwargs in (dict(client_uid=0), dict(client_uid=True),
                       dict(policy_pin=self.cfg['release_pin']), dict(release_pin=''),
                       dict(image='some-image'), dict(command='/bin/sh')):
            with self.subTest(kwargs=kwargs), self.assertRaises((PermissionError, ValueError)):
                parse_enrollment(frame(dict(self.cfg, **kwargs)))

    def test_missing_or_mutable_enrollment_is_never_synthesized(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'enrollment.json'
            fd=os.open(tmp,os.O_RDONLY|os.O_DIRECTORY)
            try:
                with self.assertRaises(OSError):
                    read_enrollment(fd, ('enrollment.json',), os.getuid(), lambda _: None)
                p.write_bytes(frame(self.cfg))
                p.chmod(0o600)
                self.assertEqual(read_enrollment(fd,('enrollment.json',),os.getuid(),lambda _: None),
                                 self.cfg)
                p.chmod(0o666)
                with self.assertRaises(PermissionError):
                    read_enrollment(fd,('enrollment.json',),os.getuid(),lambda _: None)
            finally:
                os.close(fd)
