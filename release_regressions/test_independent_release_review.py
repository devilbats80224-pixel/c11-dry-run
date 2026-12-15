"""Release approval is bound to the exact tested artifact, never a caller's pass flag."""
from hashlib import sha256
import json
import os
import subprocess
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

    def test_same_registered_roles_cover_two_exact_releases(self):
        from independent_release_review import protected_issue_packet
        from unittest.mock import Mock
        pin='046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c2964fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5'
        pkey='047cf27b188d034f7e8a52380304b51ac3c08969e277f21b35a60b48fc4766997807775510db8ed040293d9ac69f7430dbba7dade63ce982299e04b79d227873d1'
        act=Mock(return_value=True)
        old=self.make()
        new=self.make(ci=dict(CI,head='c'*40),candidate_runtime='e'*64)
        make=lambda x,n: protected_issue_packet(x,release_pin=pin,policy_pin=pkey,base_ms=12,
                        checked_ms=100,clock_ms=200,ttl_ms=60_000,nonce=n,record_authorizes=act)
        a,b=[json.loads(make(x,nonce*64)) for x,nonce in [(old,'1'),(new,'2')]]
        self.assertEqual((a['release_pin'],b['release_pin']),(pin,pin))
        self.assertNotEqual(a['ticket_hex'],b['ticket_hex'])
        self.assertEqual(act.call_count,2)
        if binary := os.getenv('C11_NATIVE_RELEASE_REVIEW_TEST_BINARY'):
            for packet in (a,b):
                raw=json.dumps(packet,sort_keys=True,separators=(',',':')).encode()
                result=subprocess.run([binary,'--validate-test-envelope'],input=raw,check=True,capture_output=True)
                self.assertEqual(result.stdout,b'C11_NATIVE_INDEPENDENT_RELEASE_ENVELOPE_PASS_NOT_SIGNED\n')
        self.assertEqual(json.loads(bytes.fromhex(b['ticket_hex']))['candidate_runtime'],'e'*64)
        act.return_value=False
        with self.assertRaisesRegex(ValueError,'INDEPENDENT_ISSUANCE_POLICY_REQUIRED'):
            make(new,'3'*64)

    def test_policy_is_reopened_and_revocation_is_not_cached(self):
        from independent_release_review import current_policy_authorizer
        scopes=[POLICY.copy(),dict(POLICY,state='revoked')]
        pin='04'+'a'*128
        verifier='04'+'b'*128
        authorize=current_policy_authorizer(
            read_policy=lambda: scopes.pop(0),read_enrollment=lambda:dict(release_pin=pin,policy_pin=verifier))
        receipt=self.make()['bindings']
        ask=dict(release_pin=pin,policy_pin=verifier,operation='paper_only_cutover',review_digest='f'*64,
                 **{k:receipt[k] for k in ('scope_digest','ledger_digest','policy_revision','policy_digest')})
        self.assertTrue(authorize(ask))
        self.assertFalse(authorize(ask))


class FreshAccountReview(unittest.TestCase):
    # Disposable test data; none of these records can authorize a launch.
    def make(self, **changes):
        from independent_release_review import digest, prepare_fresh_review
        scope = dict(mode='FRESH_PAPER_EPOCH_V1', dry_run=True, wallet_usdt=1000,
                     old_snapshot_receipt_sha=digest(BACKUP), new_volume_identity='8'*64,
                     ledger_identity=[1,11], lock_identity=[1,12], archive_identity=[1,13],
                     native_row_zero_proof_sha='9'*64, publication_binding='a'*64, generation_floor=12)
        zero = dict(state='FRESH_NATIVE_EMPTY_READONLY', scope_digest=digest(scope),
                    volume_identity=scope['new_volume_identity'], proof_sha=scope['native_row_zero_proof_sha'],
                    wallet_usdt=1000, trades=0, orders=0, pending=0, held=0)
        predecessor = dict(volume_identity='e'*64, publication_binding=scope['publication_binding'],
                           generation_floor=scope['generation_floor'], runtime_scope_sha='f'*64)
        args=dict(ci=CI, backup=BACKUP, current=BACKUP, rollback=OLD, scope=scope,
                  predecessor=predecessor, candidate_runtime='6'*64, catalog_digest='7'*64,
                  verify_artifact=lambda _: 'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED',
                  read_zero_proof=lambda _: zero)
        return prepare_fresh_review(**(args | changes))

    def test_only_fresh_exact_bound_evidence_can_be_reviewed(self):
        review=self.make()
        self.assertEqual(review['state'],'FRESH_PAPER_REVIEW_NOT_AUTHORIZED')
        self.assertEqual(review['operation'],'paper_only_fresh_epoch')
        self.assertEqual(review['bindings']['candidate_base_image'],IMAGE)
        self.assertNotIn('signature',review)
        self.assertNotIn('launch',review)

    def test_rejects_old_resume_mismatched_feed_or_untrusted_empty_proof(self):
        cases = [
            dict(current=dict(BACKUP,unconfirmed=1)),
            dict(verify_artifact=lambda _: True),
            dict(read_zero_proof=lambda _: True),
            dict(read_zero_proof=lambda _: {'wallet_usdt':1000,'orders':0,'trades':0}),
            dict(predecessor=dict(volume_identity='8'*64, publication_binding='a'*64,
                                  generation_floor=12, runtime_scope_sha='f'*64)),
            dict(predecessor=dict(volume_identity='e'*64, publication_binding='b'*64,
                                  generation_floor=12, runtime_scope_sha='f'*64)),
        ]
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.make(**changes)

    def test_fresh_policy_preflight_is_distinct_and_bound_to_review_and_scope(self):
        from independent_release_review import digest, prepare_fresh_authorization_expectation
        review=self.make()
        def scope():
            return dict(mode='FRESH_PAPER_EPOCH_V1', dry_run=True, wallet_usdt=1000,
                        old_snapshot_receipt_sha=digest(BACKUP),new_volume_identity='8'*64,
                        ledger_identity=[1,11],lock_identity=[1,12],archive_identity=[1,13],
                        native_row_zero_proof_sha='9'*64,publication_binding='a'*64,generation_floor=12)
        policy=dict(schema='C11_PAPER_FRESH_EPOCH_OWNER_INTENT_V1',operation='paper_only_fresh_epoch',
                    state='active',review_digest=digest(review),scope_digest=digest(scope()),
                    policy_revision=3,owner_nonce='4'*64,starts_ms=1000,expires_ms=61000)
        def check(**overrides):
            return prepare_fresh_authorization_expectation(**(dict(review=review, scope=scope(),
                policy=policy, now_ms=1100)|overrides))
        result=check()
        self.assertEqual(result['state'],'FRESH_PAPER_EXPECTATION_NOT_AUTHORIZED')
        self.assertEqual(result['expected'],dict(scope=scope(),candidate_runtime='6'*64,
            catalog_digest='7'*64,ci_evidence=digest(CI),rollback_image=OLD,
            owner_nonce='4'*64,policy_digest=digest(policy),policy_revision=3))
        for bad in (
            dict(policy=policy|{'operation':'paper_only_cutover'}),
            dict(policy=policy|{'state':'revoked'}),
            dict(scope=scope()|{'new_volume_identity':'f'*64}),
            dict(review=review|{'bindings':review['bindings']|{'old_backup':'2'*64}}),
            dict(policy=policy|{'policy_revision':True}),
            dict(policy=policy|{'expires_ms':999999}),
            dict(now_ms=61000),dict(now_ms=999)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                check(**bad)

if __name__=='__main__':
    unittest.main()
