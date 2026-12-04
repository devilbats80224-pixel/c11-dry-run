"""Release approval is bound to the exact tested artifact, never a caller's pass flag."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from independent_release_review import prepare_review

IMAGE = 'sha256:' + 'a' * 64
OLD = 'sha256:' + 'b' * 64
MANIFEST = 'sha256:' + 'c' * 64
H = '1' * 64
HEAD = '2' * 40
MERGED = '3' * 40
CI = dict(state='CHECKS_VERIFIED_NOT_AUTHORIZED', merged=MERGED, head=HEAD,
          verified_local_image_id=IMAGE, github_artifact_digest=MANIFEST)
BACKUP = dict(state='EXACT_READONLY_RESTORE', source_db_versions_stable=True,
              open=0, orders_open=0, unconfirmed=0, ledger_binding=H,
              held_position_fingerprint='2'*64,
              restored_full_logical_hashes={'trades.c11.paper.sqlite':'3'*64,'intents.sqlite':'4'*64})
POLICY = dict(schema='PAPER_LAUNCH_POLICY_V1',state='active',policy_revision=1,
              ledger_digest=H,scope_digest='5'*64)


class Review(unittest.TestCase):
    def make(self, **changes):
        args=dict(ci=CI, backup=BACKUP, current=BACKUP, policy=POLICY,
                  rollback=OLD, parent=OLD, native_image=IMAGE,
                  candidate_runtime='6'*64, catalog_digest='7'*64,
                  verify_artifact=lambda _: 'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED')
        return prepare_review(**(args | changes))

    def test_binds_review_but_never_signs_or_self_approves(self):
        r=self.make()
        self.assertEqual(r['state'],'PAPER_RELEASE_REVIEW_NOT_AUTHORIZED')
        self.assertEqual(r['bindings']['candidate_base_image'], IMAGE)
        self.assertEqual(r['bindings']['ledger_digest'], H)
        self.assertEqual(r['bindings']['backup_evidence'],sha256(
            json.dumps(BACKUP,sort_keys=True,separators=(',',':')).encode()).hexdigest())
        self.assertNotIn('signature',r)

    def test_rejects_bad_or_unproven_inputs(self):
        for changes in (dict(native_image=OLD),dict(parent=IMAGE),
                        dict(current=dict(BACKUP,unconfirmed=1)),
                        dict(current=dict(BACKUP,ledger_binding='f'*64)),
                        dict(policy=dict(POLICY,state='revoked')),
                        dict(policy=dict(POLICY,ledger_digest='f'*64)),
                        dict(ci=dict(CI,state='PR_ALL_GREEN_ONLY')),
                        dict(ci=dict(CI,github_artifact_digest='latest')),
                        dict(verify_artifact=lambda _: True)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.make(**changes)

if __name__=='__main__':
    unittest.main()
