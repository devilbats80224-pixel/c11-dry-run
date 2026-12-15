"""Exercise the explicit system registration contract only with isolated capabilities."""
import unittest
from launcher_policy_relay import expected_mac_policy_service_spec
from mac_admin_registration import PLIST, PROGRAM, is_exact_registered_job, prepare_enrollment_packet, prepare_idle_admin_review, qualify_dormant_registration, qualify_registration, register_checked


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

    def test_protected_enrollment_packet_rejects_unapproved_or_mismatched_inputs(self):
        from hashlib import sha256
        from launcher_policy_relay import frame
        from test_mac_policy_boot import P256_PUBLIC_FIXTURE
        files={PROGRAM:b'program', PLIST:b'plist', PROGRAM.replace('MacOS/paper-release-policy',
                                                                    'Resources/paper-policy.pyz'):b'payload'}
        owner=dict(schema='PAPER_LAUNCH_POLICY_V1',state='active',policy_revision=7,
                   ledger_digest='d'*64,scope_digest='e'*64)
        args=dict(package_files=files, review_scope=owner, client_uid=501,
                  policy_pin=P256_PUBLIC_FIXTURE, release_pin='a'*64,
                  signer=b'native signer', verifier=b'native verifier')
        with self.assertRaisesRegex(PermissionError,'TRUST_NOT_READY'):
            prepare_enrollment_packet(**args, verify_approval=lambda _:False)
        observed=[]
        def verify(receipt):
            observed.append(receipt)
            return receipt['scope_sha256']==sha256(frame(owner)).hexdigest()
        result=prepare_enrollment_packet(**args, verify_approval=verify)
        self.assertSetEqual(set(result), {'admin-review.json', 'standing.json', 'enrollment.json',
                                         'standing_public_trust.json'})
        from pin_postmerge_parent import bind_standing_stage
        public = result['standing_public_trust.json']
        public_digest = observed[0]['worker_public_trust_sha256']
        self.assertEqual(sha256(public).hexdigest(), public_digest)
        self.assertEqual(public, frame(dict(schema='C11_STANDING_ENTRY_TRUST_V1',
             ledger_digest=owner['ledger_digest'], scope_digest=owner['scope_digest'],
             release_public_key=args['release_pin'], policy_public_key=args['policy_pin']))[:-1])
        stock_stage = f"AUTH_SHA=None\nRUNTIME_SHA={'b'*64!r}\nCATALOG_SHA={'c'*64!r}\n"
        self.assertIn(f"STANDING_TRUST_SHA={public_digest!r}", bind_standing_stage(
            stock_stage, public, enrolled_digest=public_digest))
        swapped = public.replace(owner['ledger_digest'].encode(), b'f'*64)
        with self.assertRaisesRegex(ValueError, 'C11_STANDING_STAGE_UNVERIFIED'):
            bind_standing_stage(stock_stage, swapped, enrolled_digest=public_digest)
        self.assertEqual(result['standing.json'],frame(owner))
        self.assertNotIn(b'native signer',result['enrollment.json'])
        self.assertEqual(observed[0]['operation'],'register_fixed_paper_service')
        self.assertNotIn('candidate_image',observed[0])
        with self.assertRaises(PermissionError):
            prepare_enrollment_packet(**dict(args,review_scope=dict(owner,state='revoked')),
                                      verify_approval=lambda _:True)

    def test_owner_review_exposes_digests_not_a_policy_or_authorization(self):
        from mac_admin_registration import PAYLOAD, preview_enrollment_review
        from test_mac_policy_boot import P256_PUBLIC_FIXTURE
        params=dict(package_files={PROGRAM:b'program', PLIST:b'plist', PAYLOAD:b'payload'},
                    review_scope=dict(schema='PAPER_LAUNCH_POLICY_V1',state='active',
                                      policy_revision=7,scope_digest='a'*64,ledger_digest='b'*64),
                    client_uid=501,policy_pin=P256_PUBLIC_FIXTURE,release_pin='a'*64,
                    signer=b'signer',verifier=b'verifier')
        shown=preview_enrollment_review(**params)
        actual=[]
        prepare_enrollment_packet(**params, verify_approval=lambda r: not actual.append(r))
        self.assertEqual(shown['request'],actual[0])
        self.assertFalse(shown['authorizes_dry_run'])
        self.assertFalse(shown['authorizes_enrollment'])
        self.assertNotIn(P256_PUBLIC_FIXTURE,str(shown))
        self.assertFalse(any(name.endswith('.json') for name in shown))
        with self.assertRaises(PermissionError):
            preview_enrollment_review(**dict(params,review_scope={'state':'active'}))

    def test_idle_install_review_does_not_need_a_key_or_release(self):
        from hashlib import sha256
        from launcher_policy_relay import frame
        from mac_admin_registration import PAYLOAD
        files={PROGRAM:b'program', PLIST:b'fixed plist', PAYLOAD:b'payload'}
        reviewed = []
        def independent_review(record):
            reviewed.append(record)
            return True
        record=prepare_idle_admin_review(files,verify_approval=independent_review)
        self.assertEqual(record, frame(dict(schema='C11_MAC_ADMIN_INSTALLED_REVIEW_V1',
             program_sha256=sha256(files[PROGRAM]).hexdigest(),
             plist_sha256=sha256(files[PLIST]).hexdigest(),
             payload_sha256=sha256(files[PAYLOAD]).hexdigest())))
        self.assertEqual(reviewed[0]['operation'],'install_fixed_paper_service_idle')
        self.assertEqual(reviewed[0]['authorizes_dry_run'],False)
        with self.assertRaisesRegex(PermissionError,'TRUST_NOT_READY'):
            prepare_idle_admin_review(files,verify_approval=lambda _:False)

    def test_operator_can_register_reviewed_dormant_service_without_release(self):
        spec = expected_mac_policy_service_spec()
        spec.pop('BundleProgram')
        spec['Program'] = PROGRAM
        self.assertTrue(qualify_dormant_registration(spec, reviewed=True, existing_state=()))
        self.assertFalse(qualify_dormant_registration(spec, reviewed=False, existing_state=()))
        self.assertFalse(qualify_dormant_registration(dict(spec,RunAtLoad=True),
                                                      reviewed=True,existing_state=()))
        for path in ('standing.json','enrollment.json','staged.json'):
            with self.subTest(path=path):
                self.assertFalse(qualify_dormant_registration(spec, reviewed=True, existing_state=(path,)))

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


    def test_fresh_signed_package_gate_uses_independent_team_and_never_enrolls(self):
        import plistlib
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from mac_admin_registration import qualify_fresh_signed_package
        label='org.pokadot.paper-fresh-release'
        program='Contents/MacOS/paper-fresh-release-policy'
        with TemporaryDirectory() as tmp:
            app=Path(tmp)/'PaperFreshRelease.app'
            items={'Contents/Info.plist':plistlib.dumps(dict(CFBundleIdentifier=label,
                     CFBundleExecutable='paper-fresh-release-policy')),
                   'Contents/Library/LaunchDaemons/'+label+'.plist':plistlib.dumps(dict(Label=label,
                     RunAtLoad=False,BundleProgram=program)),
                   program:b'fixture launcher','Contents/Resources/fresh-policy.pyz':b'fixture payload',
                   'Contents/MacOS/fresh-release-signer':b'release fixture',
                   'Contents/MacOS/fresh-policy-signer':b'policy fixture',
                   'Contents/MacOS/verify-pinned-signature':b'verifier fixture'}
            for name,content in items.items():
                path=app/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(content)
                if '/MacOS/' in name:
                    path.chmod(0o500)
            admin=dict(schema='C11_ADMIN_REVIEWED_FRESH_PACKAGE_V1',label=label,team='ABCDEF1234',
                       files={k:sha256(v).hexdigest() for k,v in items.items()})
            def code_identity(bundle,*,expected_identifier,expected_team):
                return (bundle,expected_identifier,expected_team)==(app,label,'ABCDEF1234')
            out=qualify_fresh_signed_package(app,read_admin_review=lambda:admin,inspect_code_identity=code_identity)
            self.assertFalse(out['authorizes_enrollment'])
            self.assertFalse(out['authorizes_dry_run'])
            with self.assertRaises(PermissionError):
                qualify_fresh_signed_package(app,read_admin_review=lambda:admin|{'team':'ZZZZZZ9999'},
                                             inspect_code_identity=code_identity)
            with self.assertRaises(PermissionError):
                qualify_fresh_signed_package(app,read_admin_review=lambda:admin,inspect_code_identity=lambda *_args,**_kw:False)
            role=app/'Contents/MacOS/fresh-policy-signer'
            role.unlink()
            role.symlink_to(app/'Contents/MacOS/fresh-release-signer')
            with self.assertRaises(PermissionError):
                qualify_fresh_signed_package(app,read_admin_review=lambda:admin,inspect_code_identity=code_identity)

if __name__ == '__main__':
    unittest.main()
