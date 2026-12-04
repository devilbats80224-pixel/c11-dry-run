"""Only an independently reviewed and matched public-enrollment package may stage."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from mac_admin_registration import APP, PLIST, PROGRAM, prepare_enrollment_packet
from mac_enrollment_seal import verify_public_enrollment
from test_mac_policy_boot import P256_PUBLIC_FIXTURE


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


if __name__=='__main__':
    unittest.main()
