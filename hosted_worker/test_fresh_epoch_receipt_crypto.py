"""Offline disposable Ed25519 fixtures. No real enrolled key or runtime wiring."""
from hashlib import sha256
from pathlib import Path
import sys
import unittest

SRC = Path(__file__).resolve().parent / 'source'
sys.path[:0] = [str(SRC/'c11_owned_modules'), str(SRC/'c11_worker')]
from binding import canonical
from fresh_epoch_receipt import POLICY_SCHEMA, PURPOSE, SCHEMA, verify_current_fresh_epoch
from standing_release_receipt import verify as verify_legacy


class CryptoReceipt(unittest.TestCase):
    def setUp(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except ImportError:
            self.skipTest('run in the existing offline Linux base with cryptography')
        self.r, self.p = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.rk, self.pk = self.r.public_key().public_bytes_raw(), self.p.public_key().public_bytes_raw()
        self.scope = dict(mode='FRESH_PAPER_EPOCH_V1', dry_run=True, wallet_usdt=1000,
            old_snapshot_receipt_sha='a'*64, new_volume_identity='b'*64,
            ledger_identity=[1,2], lock_identity=[1,3], archive_identity=[1,4],
            native_row_zero_proof_sha='c'*64, publication_binding='d'*64, generation_floor=8)
        self.expected = dict(scope=self.scope, candidate_runtime='e'*64,
             catalog_digest='f'*64, ci_evidence='1'*64, rollback_image='sha256:'+'2'*64,
             owner_nonce='3'*64, policy_digest='4'*64, policy_revision=7)
        self.ticket = {k:v for k,v in self.expected.items() if k!='scope'} | dict(
             schema=SCHEMA, operation=PURPOSE, issuer=sha256(self.rk).hexdigest(),
             scope_digest=sha256(canonical(self.scope)).hexdigest(), issued_ms=100, expires_ms=2000)
        self.challenge = '5'*64
        self.spent = set()
        self.calls = []

    def current(self, ticket=None, status=None, expected=None, challenge=None, *, now=500,
                release_signer=None, policy_signer=None):
        raw = canonical(self.ticket if ticket is None else ticket)
        ping = dict(schema=POLICY_SCHEMA, operation=PURPOSE, state='active',
              owner_nonce=self.ticket['owner_nonce'], ticket_sha256=sha256(raw).hexdigest(),
              challenge=self.challenge, observed_ms=300, expires_ms=600)
        ping = canonical(ping if status is None else ping | status)
        def unspent(n,d):
            self.calls.append((n,d))
            return n not in self.spent
        return verify_current_fresh_epoch(raw,(release_signer or self.r).sign(raw),self.rk,
            self.expected if expected is None else expected,
            self.challenge if challenge is None else challenge,
            ping,(policy_signer or self.p).sign(ping), self.pk,now,unspent)

    def test_dual_signature_fresh_purpose_and_durable_dependency(self):
        self.assertTrue(self.current())
        self.assertEqual(len(self.calls),1)
        self.spent.add(self.ticket['owner_nonce'])
        self.assertFalse(self.current())  # Replay denied only by fixture's consumed state.
        self.assertFalse(self.current(challenge='6'*64))

    def test_wrong_signed_purpose_and_legacy_route_substitutions(self):
        self.assertFalse(self.current(ticket=self.ticket | {'operation':'paper_only_cutover'}))
        self.assertFalse(self.current(status={'operation':'paper_only_cutover'}))
        # Even an authentic signature on this new ticket is never an ordinary
        # release approval; feed exact ordinary expected binding keys.
        from standing_release_receipt import BINDINGS
        exp={k:self.ticket.get(k,'7'*64) for k in BINDINGS}
        raw=canonical(self.ticket)
        self.assertFalse(verify_legacy(raw,self.r.sign(raw),self.rk,exp,500))
        self.assertEqual(self.calls,[])

    def test_tampered_trusted_scope_and_stale_proof_refused(self):
        for k,v in [('old_snapshot_receipt_sha','7'*64),('new_volume_identity','7'*64),
                    ('native_row_zero_proof_sha','7'*64),('ledger_identity',[1,7]),
                    ('archive_identity',[1,8]),('lock_identity',[1,9]),('publication_binding','7'*64),
                    ('generation_floor',9),('wallet_usdt',900),('dry_run',False)]:
            with self.subTest(k=k):
                self.assertFalse(self.current(expected=self.expected | {'scope':self.scope | {k:v}}))
        self.assertFalse(self.current(now=600))
        self.assertFalse(self.current(status={'ticket_sha256':'7'*64}))
        self.assertFalse(self.current(status={'state':'revoked'}))
        self.assertEqual(self.calls,[])

    def test_wrong_signature_and_wrong_owner_nonce_never_consult_nonce_state(self):
        self.assertFalse(self.current(release_signer=self.p))
        self.assertFalse(self.current(policy_signer=self.r))
        self.assertFalse(self.current(ticket=self.ticket | {'owner_nonce':'8'*64}))
        self.assertFalse(self.current(status={'owner_nonce':'8'*64}))
        self.assertEqual(self.calls,[])

    def admission_fixture(self):
        import test_fresh_epoch_readonly
        files=test_fresh_epoch_readonly.Validation("test_no_mutation")
        files.setUp()
        self.addCleanup(files.doCleanups)
        scope=self.scope | files.scope
        for role in ('ledger_identity','archive_identity','lock_identity'):
            scope[role]=list(scope[role])
        self.scope=scope
        self.expected['scope']=scope
        self.ticket['scope_digest']=sha256(canonical(scope)).hexdigest()
        return files

    def admit(self, files, *, release_key=None, owner_status=None, clock_ms=lambda:500):
        from fresh_epoch_admission import admit_signed_fresh_epoch
        from test_fresh_epoch_nonce_contract import consume_fixture
        from contextlib import closing
        import sqlite3
        raw=canonical(self.ticket)
        proof=canonical(dict(schema=POLICY_SCHEMA,operation=PURPOSE,state=owner_status or 'active',
            owner_nonce=self.ticket['owner_nonce'],ticket_sha256=sha256(raw).hexdigest(),
            challenge=self.challenge,observed_ms=300,expires_ms=600))
        dbfile=files.root/'isolated-test-authorizations.sqlite3'
        if not dbfile.is_file():
            with closing(sqlite3.connect(dbfile)) as db, db:
                db.execute('CREATE TABLE enrollment (nonce TEXT PRIMARY KEY, old_volume TEXT NOT NULL, '
                    'fresh_volume TEXT NOT NULL, scope_sha TEXT NOT NULL, ticket_sha TEXT NOT NULL, consumed INTEGER NOT NULL)')
                db.execute('CREATE TABLE used_fresh_volumes (volume TEXT PRIMARY KEY, nonce TEXT NOT NULL UNIQUE)')
                db.execute('INSERT INTO enrollment VALUES (?,?,?,?,?,0)', (self.ticket['owner_nonce'],'0'*64,
                    self.scope['new_volume_identity'],self.ticket['scope_digest'],sha256(raw).hexdigest()))
        def unspent(nonce, ticket_digest):
            with closing(sqlite3.connect(dbfile)) as db:
                return db.execute('SELECT consumed FROM enrollment WHERE nonce=? AND ticket_sha=?',
                                  (nonce,ticket_digest)).fetchone()==(0,)
        def spend(nonce,ticket,volume,scope):
            self.calls.append((nonce,ticket,volume,scope))
            return consume_fixture(dbfile,nonce,ticket_digest=ticket,fresh_digest=volume,fresh_scope_digest=scope)
        return admit_signed_fresh_epoch(files.root,files.fd,files.old,ticket=raw,
            signature=(release_key or self.r).sign(raw),release_key=self.rk,
            installed_expected=self.expected,challenge=self.challenge,
            status=proof,status_signature=self.p.sign(proof),policy_key=self.pk,clock_ms=clock_ms,
            owner_nonce_is_unspent=unspent,consume_once=spend)

    def test_native_admission_verifies_both_roles_and_spends_exact_fresh_scope_once(self):
        files=self.admission_fixture()
        self.assertTrue(self.admit(files))
        self.assertFalse(self.admit(files))
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.calls[0][-2:],(self.scope['new_volume_identity'],self.ticket['scope_digest']))

    def test_revoked_or_bad_signature_never_spends(self):
        files=self.admission_fixture()
        self.assertFalse(self.admit(files,owner_status='revoked'))
        self.assertFalse(self.admit(files,release_key=self.p))
        self.assertEqual(self.calls,[])
        self.assertTrue(self.admit(files))

    def test_valid_signed_ticket_cannot_spend_against_unsafe_target_files(self):
        files=self.admission_fixture()
        prior=files.root/'intents.sqlite'
        prior.touch()
        self.assertFalse(self.admit(files))
        self.assertEqual(self.calls,[])
        prior.unlink()
        self.assertTrue(self.admit(files))

    def test_ticket_expires_during_filesystem_probe_never_spends(self):
        files=self.admission_fixture()
        ticks=iter((500,600))
        self.assertFalse(self.admit(files,clock_ms=lambda:next(ticks)))
        self.assertEqual(self.calls,[])
        self.assertTrue(self.admit(files))

    def test_consumed_receipt_crosses_worker_pipe_but_not_restart_boundary(self):
        import json,os,threading
        from fresh_epoch_receipt import verify_fresh_consumption
        from standing_launch_wire import PolicyWire
        raw=canonical(self.ticket)
        expected=canonical(dict(schema='C11_FRESH_POLICY_CONSUME_V1',challenge=self.challenge,
            receipt_sha256=sha256(raw).hexdigest(),owner_nonce=self.expected['owner_nonce'],
            volume_identity=self.scope['new_volume_identity'],scope_digest=self.ticket['scope_digest']))+b'\n'
        status=canonical(dict(schema='C11_PAPER_FRESH_EPOCH_CONSUMED_V1',operation=PURPOSE,
            owner_nonce=self.expected['owner_nonce'],ticket_sha256=sha256(raw).hexdigest(),
            new_volume_identity=self.scope['new_volume_identity'],scope_digest=self.ticket['scope_digest'],
            challenge=self.challenge,at_ms=400))
        rr,rw=os.pipe()
        qr,qw=os.pipe()
        received=[]
        def broker():
            try:
                received.append(os.read(qr,512))
                os.write(rw,canonical(dict(schema='C11_FRESH_POLICY_CONSUME_REPLY_V1',
                         status=status.hex(),signature=self.p.sign(status).hex()))+b'\n')
            finally:
                os.close(qr)
                os.close(rw)
        thread=threading.Thread(target=broker)
        thread.start()
        try:
            reply,sig=PolicyWire(rr,qw).consume_fresh(self.challenge,sha256(raw).hexdigest(),
                self.expected['owner_nonce'],self.scope['new_volume_identity'],self.ticket['scope_digest'])
        finally:
            os.close(qw)
            os.close(rr)
            thread.join(3)
        self.assertEqual(received,[expected])
        self.assertTrue(verify_fresh_consumption(raw,self.expected,reply,sig,self.pk,started_ms=399,now_ms=500))
        self.assertFalse(verify_fresh_consumption(raw,self.expected,reply,sig,self.pk,started_ms=401,now_ms=500))
        self.assertFalse(verify_fresh_consumption(raw,self.expected,reply,sig,self.rk,started_ms=399,now_ms=500))
        self.assertFalse(verify_fresh_consumption(raw,self.expected,reply,sig,self.pk,
                                                started_ms=399,now_ms=500,challenge='6'*64))

    def test_actual_child_verifier_uses_signed_marker_and_rejects_prior_process(self):
        from time import time_ns
        from unittest.mock import patch
        import history_startup_receipt as startup
        import outer_seed_lock as outer
        import release_stage
        files=self.admission_fixture()
        now=time_ns()//1_000_000
        marker=files.root/('c11-fresh-epoch-'+self.expected['owner_nonce']+'.consumed')
        def install(at):
            ticket=canonical(self.ticket | {'issued_ms':at-200,'expires_ms':at+500})
            status=canonical(dict(schema='C11_PAPER_FRESH_EPOCH_CONSUMED_V1',operation=PURPOSE,
                owner_nonce=self.expected['owner_nonce'],ticket_sha256=sha256(ticket).hexdigest(),
                new_volume_identity=self.scope['new_volume_identity'],scope_digest=self.ticket['scope_digest'],
                challenge=self.challenge,at_ms=at))
            marker.write_bytes(canonical(dict(schema='C11_FRESH_DURABLE_CONSUMPTION_V1',
                status=status.hex(),signature=self.p.sign(status).hex())))
            marker.chmod(0o600)
            return self.expected,ticket,self.r.sign(ticket),self.rk,self.pk,{'fixture':True},()
        backup=canonical({'fixture':True})
        self.scope['old_snapshot_receipt_sha']=sha256(backup).hexdigest()
        self.ticket['scope_digest']=sha256(canonical(self.scope)).hexdigest()
        with patch.multiple(outer,ROOT=files.root,LEDGER=files.ledger,LOCK=files.lock), \
             patch.object(release_stage,'_load_detached_fresh',return_value=install(now)) as read:
            startup._require_fresh_docker_child_envelope({})
            read.return_value=install(now-86400000)
            with self.assertRaisesRegex(startup.Hold,'C11_HISTORY_CHILD_NO_AUTHORIZED_RELEASE'):
                startup._require_fresh_docker_child_envelope({})


if __name__ == '__main__':
    unittest.main()
