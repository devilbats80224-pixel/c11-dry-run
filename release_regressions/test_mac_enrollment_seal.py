"""Only an independently reviewed and matched public-enrollment package may stage."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from mac_admin_registration import APP, PLIST, PROGRAM, prepare_enrollment_packet
from mac_enrollment_seal import verify_public_enrollment
from test_mac_policy_boot import P256_PUBLIC_FIXTURE



def frame_policy():
    from launcher_policy_relay import frame
    return frame(dict(schema='PAPER_LAUNCH_POLICY_V1',state='active',policy_revision=1,
                      ledger_digest='d'*64,scope_digest='e'*64))


class Seal(unittest.TestCase):
    def test_installed_manifests_and_live_scope_match_one_time_review(self):
        scope = dict(schema='PAPER_LAUNCH_POLICY_V1',state='active',policy_revision=1,
                     ledger_digest='d'*64,scope_digest='e'*64)
        args=dict(package_files={PROGRAM:b'p',PLIST:b'l',APP+'/Contents/Resources/paper-policy.pyz':b'b'},
                  review_scope=scope,client_uid=501,policy_pin=P256_PUBLIC_FIXTURE,release_pin='a'*64,
                  signer=b's',verifier=b'v')
        reviewed=[]
        def review(r):
            reviewed.append(r)
            return True
        packet=prepare_enrollment_packet(**args,verify_approval=review)
        approved=reviewed[0]
        def check(**overrides):
            return verify_public_enrollment(**(dict(packet=packet,current_admin_review=packet['admin-review.json'],
                    approve_record=approved, actual_scope=scope, signer=b's', verifier=b'v',
                    current_role_pins=(args['release_pin'],args['policy_pin']))|overrides))
        self.assertEqual(check(),'READY_TO_INSTALL_PUBLIC_TRUST_NOT_AUTHORIZED_TO_LAUNCH')
        for changes in (dict(current_admin_review=b'wrong'),dict(approve_record=dict(approved,scope_sha256='f'*64)),
                        dict(actual_scope=dict(scope,state='revoked')),dict(signer=b'other'),
                        dict(current_role_pins=(args['policy_pin'],args['release_pin'])),
                        dict(packet=dict(packet, **{'standing_public_trust.json':b'{ }'})),
                        dict(packet=dict(packet, **{'staged.json':json.dumps(dict(fake=True)).encode()}))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check(**changes)


    def test_fixed_installed_roles_are_checked_before_registration(self):
        import plistlib
        from mac_admin_registration import PAYLOAD, _matches_fixed_job
        from mac_enrollment_seal import verify_fixed_bundle
        from mac_policy_boot import _SIGNER, _VERIFIER
        from launcher_policy_relay import expected_mac_policy_service_spec

        spec=expected_mac_policy_service_spec()
        spec.pop('BundleProgram')
        spec['Program']=PROGRAM
        self.assertTrue(_matches_fixed_job(spec))
        pkg={PROGRAM:b'app',PLIST:plistlib.dumps(spec),PAYLOAD:b'payload'}
        scope=dict(schema='PAPER_LAUNCH_POLICY_V1',state='active',policy_revision=1,
                   ledger_digest='d'*64,scope_digest='e'*64)
        review=[]
        packet=prepare_enrollment_packet(package_files=pkg,review_scope=scope,
                   client_uid=501,policy_pin=P256_PUBLIC_FIXTURE,release_pin='a'*64,
                   signer=b's',verifier=b'v',verify_approval=lambda req: not review.append(req))
        parts=lambda path: tuple(path[1:].split('/'))
        files={parts(p):b for p,b in pkg.items()}
        files[('private','var','db','paper-release','admin-review.json')]=packet['admin-review.json']
        files[_SIGNER]=b's'
        files[_VERIFIER]=b'v'
        check=lambda: verify_fixed_bundle(lambda path,lim: files[path], packet,
                                       independently_approved=review[0], actual_scope=scope,
                                       current_role_pins=('a'*64,P256_PUBLIC_FIXTURE))
        self.assertEqual(check(),'READY_TO_INSTALL_PUBLIC_TRUST_NOT_AUTHORIZED_TO_LAUNCH')
        for path in (parts(PROGRAM),parts(PLIST),parts(PAYLOAD),_SIGNER,_VERIFIER):
            with self.subTest(path=path):
                old=files.pop(path)
                with self.assertRaises(PermissionError):
                    check()
                files[path]=b'foreign'
                with self.assertRaises(PermissionError):
                    check()
                files[path]=old


    def test_first_registration_only_lists_missing_fixed_objects(self):
        from hashlib import sha256
        from mac_enrollment_seal import first_install_review
        from mac_policy_boot import _BASE, _VERIFIER
        def h(b): return sha256(b).hexdigest()
        files={}
        def read(parts, limit):
            if parts not in files:
                raise FileNotFoundError(parts[-1])
            return files[parts]
        packet=prepare_enrollment_packet(
            package_files={PROGRAM:b'p',PLIST:b'l',APP+'/Contents/Resources/paper-policy.pyz':b'b'},
            review_scope=json.loads(frame_policy()),client_uid=501,
            policy_pin=P256_PUBLIC_FIXTURE,release_pin='a'*64,signer=b's',verifier=b'v',
            verify_approval=lambda _:True)
        good = dict(package_verifier=b'v',package_verifier_pin=h(b'v'),
                    standing=packet['standing.json'],enrollment=packet['enrollment.json'])
        saved_scope=good['standing']
        plan=first_install_review(read,**good)
        self.assertEqual([x['kind'] for x in plan['objects']],
                         ['verify-pinned-signature','standing.json','enrollment.json'])
        self.assertFalse(plan['authorizes_dry_run'])
        with self.assertRaisesRegex(PermissionError,'FIRST_INSTALL_REFUSED'):
            first_install_review(read,**(good|dict(package_verifier=b'wrong')))
        files[_VERIFIER]=b'v'
        self.assertEqual(first_install_review(read,**good)['objects'][0]['kind'],'standing.json')
        files[_BASE+('standing.json',)]=saved_scope
        with self.assertRaisesRegex(PermissionError,'FIRST_INSTALL_REFUSED'):
            first_install_review(read,**good)
        files.clear()
        files[_BASE+('staged.json',)]=b'not a first install'
        with self.assertRaisesRegex(PermissionError,'FIRST_INSTALL_REFUSED'):
            first_install_review(read,**good)


if __name__=='__main__':
    unittest.main()
