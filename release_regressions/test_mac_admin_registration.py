"""Exercise the explicit system registration contract only with isolated capabilities."""
import unittest
from launcher_policy_relay import expected_mac_policy_service_spec
from mac_admin_registration import PLIST, PROGRAM, is_exact_registered_job, qualify_registration, register_checked


class MacAdminRegistrationTests(unittest.TestCase):
    def test_unsigned_stand_in_cannot_register_and_no_existing_job_replacement(self):
        from unittest.mock import Mock
        runner = Mock()
        with self.assertRaisesRegex(PermissionError, 'C11_MAC_ADMIN_TRUST_NOT_READY'):
            register_checked(qualify=lambda: False, query=lambda: False, bootstrap=runner)
        runner.assert_not_called()
        self.assertEqual(register_checked(qualify=lambda: True, query=lambda: True, bootstrap=runner),
                         'C11_MAC_FIXED_ENTRY_ALREADY_REGISTERED_NOT_DRY_RUN')
        runner.assert_not_called()

    def test_only_fixed_job_and_confirmed_readback(self):
        seen = []
        def bootstrap(path):
            seen.append(path)
        answers = iter((False, True))
        self.assertEqual(register_checked(qualify=lambda: True, query=lambda: next(answers),
                                          bootstrap=bootstrap),
                         'C11_MAC_FIXED_ENTRY_REGISTERED_NOT_DRY_RUN')
        self.assertEqual(seen, ['/Library/LaunchDaemons/org.pokadot.paper-release.plist'])
        with self.assertRaisesRegex(PermissionError, 'REGISTRATION_NOT_OBSERVED'):
            register_checked(qualify=lambda: True, query=lambda: False, bootstrap=bootstrap)

    def test_same_label_does_not_prove_executable_and_plist_identity(self):
        self.assertTrue(is_exact_registered_job(f"  path = {PLIST}\n  program = {PROGRAM}"))
        self.assertFalse(is_exact_registered_job(f"  path = {PLIST}\n  program = /bin/sh"))
        self.assertFalse(is_exact_registered_job(f"  path = /tmp/test.plist\n  program = {PROGRAM}"))

    def test_inactive_or_wrong_scope_cannot_qualify_even_with_valid_artifact(self):
        spec = expected_mac_policy_service_spec()
        spec.pop('BundleProgram')
        spec['Program'] = PROGRAM
        from launcher_policy_relay import frame
        from hashlib import sha256
        p = dict(schema='PAPER_LAUNCH_POLICY_V1', state='active', policy_revision=6,
                 scope_digest='e'*64, ledger_digest='f'*64)
        binding = dict(policy_revision=6, scope_digest='e'*64, ledger_digest='f'*64,
                       policy_digest=sha256(frame(p)).hexdigest())
        self.assertTrue(qualify_registration(spec, p, binding, signature_verified=True))
        self.assertFalse(qualify_registration(spec, dict(p,state='revoked'), binding, signature_verified=True))
        self.assertFalse(qualify_registration(spec, p, dict(binding,scope_digest='a'*64), signature_verified=True))
        self.assertFalse(qualify_registration(dict(spec,RunAtLoad=True), p, binding, signature_verified=True))
        self.assertFalse(qualify_registration(spec, p, binding, signature_verified=False))


if __name__ == '__main__':
    unittest.main()
