"""Bootstrap tests use only a protected temporary directory and public fixtures."""
import os
from pathlib import Path
import tempfile
import unittest

from launcher_policy_relay import frame
from mac_policy_boot import parse_enrollment, read_enrollment


P256_PUBLIC_FIXTURE = '046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c2964fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5'


class TestMacPolicyBootstrap(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(schema='C11_MAC_PAPER_ENROLLMENT_V1', client_uid=501,
                        release_pin='a'*64, policy_pin=P256_PUBLIC_FIXTURE,
                        verifier_sha256='c'*64, signer_sha256='d'*64)

    def test_enrollment_requires_two_pins_not_version_or_caller_inputs(self):
        self.assertEqual(parse_enrollment(frame(self.cfg))['client_uid'], 501)
        for kwargs in (dict(client_uid=0), dict(client_uid=True),
                       dict(release_pin=self.cfg['policy_pin']), dict(release_pin=''),
                       dict(image='some-image'), dict(command='/bin/sh')):
            with self.subTest(kwargs=kwargs), self.assertRaises((PermissionError, ValueError)):
                parse_enrollment(frame(dict(self.cfg, **kwargs)))

    def test_owner_policy_must_match_native_p256_signer_format(self):
        usable = dict(self.cfg, policy_pin=P256_PUBLIC_FIXTURE)
        self.assertEqual(parse_enrollment(frame(usable))['policy_pin'], usable['policy_pin'])
        for impossible in ('b'*64, '03'+'b'*128, '04'+'00'*64, '04'+'ff'*64, '04'+'b'*128):
            with self.subTest(impossible=impossible), self.assertRaises(PermissionError):
                parse_enrollment(frame(dict(usable, policy_pin=impossible)))

    def test_release_supports_both_formats_without_using_the_owner_point(self):
        # Public fixture: negation of the generator is another valid point.
        second = P256_PUBLIC_FIXTURE[:66] + (
            'b01cbd1c01e58065711814b583f061e9d431cca994cea1313449bf97c840ae0a')
        self.assertEqual(parse_enrollment(frame(dict(self.cfg, release_pin=second)))['release_pin'], second)
        with self.assertRaises(PermissionError):
            parse_enrollment(frame(dict(self.cfg, release_pin='04'+'00'*64)))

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


    def test_probe_safe_actionable_missing_vs_invalid_enrollment(self):
        from unittest.mock import patch
        import mac_policy_boot as boot
        with (patch.object(boot.sys,'platform','darwin'),
              patch.object(boot,'verify_enrolled_capabilities') as caps,
              patch.object(boot,'connect_mac_policy') as connect):
            for underlying, expected in (
                (FileNotFoundError('private test path'), 'C11_MAC_PAPER_ENROLLMENT_MISSING'),
                (PermissionError('private test path'), 'C11_MAC_PAPER_ENROLLMENT_INVALID'),
                (ValueError('private test path'), 'C11_MAC_PAPER_ENROLLMENT_INVALID'),
            ):
                with self.subTest(underlying=underlying), patch.object(boot,'read_enrollment',side_effect=underlying):
                    with self.assertRaisesRegex(PermissionError,expected) as caught:
                        boot.probe_installed_service()
                    self.assertEqual(boot.safe_bootstrap_failure(caught.exception),expected)
            caps.assert_not_called()
            connect.assert_not_called()

    def test_enrolled_signer_and_verifier_must_both_match_before_service_boot(self):
        from hashlib import sha256
        import mac_policy_boot as boot

        signer = b'isolated signer bytes'
        verifier = b'isolated verifier bytes'
        cfg = dict(self.cfg, signer_sha256=sha256(signer).hexdigest(),
                   verifier_sha256=sha256(verifier).hexdigest())
        blobs = {boot._SIGNER: signer, boot._VERIFIER: verifier}
        def read(parts, limit):
            return blobs[parts]

        self.assertIsNone(boot.verify_enrolled_capabilities(cfg, read))
        del blobs[boot._VERIFIER]
        with self.assertRaisesRegex(PermissionError, 'C11_MAC_PAPER_VERIFIER_UNAVAILABLE'):
            boot.verify_enrolled_capabilities(cfg, read)
        blobs[boot._VERIFIER] = b'wrong verifier'
        with self.assertRaisesRegex(PermissionError, 'C11_MAC_PAPER_VERIFIER_MISMATCH'):
            boot.verify_enrolled_capabilities(cfg, read)
        blobs[boot._VERIFIER] = verifier
        blobs[boot._SIGNER] = b'wrong signer'
        with self.assertRaisesRegex(PermissionError, 'C11_MAC_PAPER_SIGNER_MISMATCH'):
            boot.verify_enrolled_capabilities(cfg, read)

    def test_production_probe_uses_only_enrolled_client_and_staged_proof(self):
        from unittest.mock import patch
        import sys
        import mac_policy_boot as boot
        source=Path(__file__).resolve().parents[1]/'hosted_worker/source'
        for name in ('c11_owned_modules','c11_worker'):
            sys.path.insert(0,str(source/name))
            self.addCleanup(sys.path.pop,0)

        expected={'policy_revision':2}
        t,s=b'ticket fixture',b'fixture signature'
        with (patch.object(boot.sys,'platform','darwin'),
              patch.object(boot.os,'geteuid',return_value=501),
              patch.object(boot,'read_enrollment',return_value=self.cfg) as enroll,
              patch.object(boot,'verify_enrolled_capabilities') as caps,
              patch.object(boot,'_read_protected_staged_release',return_value=(t,s,expected)) as stage,
              patch.object(boot,'connect_mac_policy',return_value=('C11_MAC_POLICY_CONNECTED_NOT_STARTED','b'*64)) as connect):
            self.assertEqual(boot.probe_installed_service(),'C11_MAC_POLICY_CONNECTED_NOT_STARTED')
            self.assertEqual(enroll.call_args.args[1:3],(boot._ENROLLMENT,0))
            self.assertEqual(stage.call_args.args[1:3],(boot._BASE+('staged.json',),0))
            self.assertEqual(connect.call_args.args,(t,s))
            self.assertEqual(connect.call_args.kwargs['policy_key'],bytes.fromhex(self.cfg['policy_pin']))
            self.assertEqual(connect.call_args.kwargs['release_key'],bytes.fromhex(self.cfg['release_pin']))
            caps.assert_called_once()
            connect.reset_mock()
            with patch.object(boot.os,'geteuid',return_value=502):
                with self.assertRaisesRegex(PermissionError,'C11_MAC_PAPER_CLIENT_UID_DENIED'):
                    boot.probe_installed_service()
            stage.side_effect=FileNotFoundError
            with self.assertRaisesRegex(PermissionError,'C11_MAC_PAPER_STAGED_RELEASE_REQUIRED'):
                boot.probe_installed_service()
            connect.assert_not_called()
