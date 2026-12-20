"""Offline composition fixture. No order execution, production input or trust material."""
import sqlite3, sys, unittest
from hashlib import sha256
from pathlib import Path
from time import time_ns
from unittest.mock import patch
sys.path[:0]=['/opt/c11_owned_modules','/opt/c11','/opt/c11_worker','/opt/c11_worker/ports']
from binding import canonical
from one_shot import native_ledger_binding
from outer_seed_lock import ScopedSeedFactory, mode
from paper_runtime import PaperState
from docker_observer import binding_for
from c11_v4_pin import REVIEWED_SCOPE
import release_stage as r
class V2Held(unittest.TestCase):
    def test_ordinary_held_wrapped_consume(self):
        self.assertEqual(mode(),'tmpfs')
        self.assertIsNone(r.AUTH_SHA)
        ledger=Path('/c11-paper/trades.c11.paper.sqlite')
        mount=[900,1001,900,1002]
        with PaperState():
            db=sqlite3.connect(ledger)
            with db:
                db.executescript('CREATE TABLE trades (id INTEGER PRIMARY KEY,is_open BOOLEAN);'
                                 'INSERT INTO trades VALUES (7,1);'
                                 'CREATE TABLE orders (id INTEGER PRIMARY KEY,ft_is_open BOOLEAN);')
            db.close()
        ledger.chmod(0o600)
        previous=ledger.read_bytes()
        scope=dict(REVIEWED_SCOPE,publication_binding=binding_for(tuple(mount)),generation_floor=7)
        doc=dict(schema='C11_DOCKER_PAPER_ENVELOPE_V2',history_quarantine=[],
                 destination_profile=dict(publication_mount=mount,generation_floor=7))
        digest=sha256(canonical(dict(runtime_scope=scope,history_quarantine=[]))).hexdigest()
        doc['paper_record']=dict(schema='C11_DOCKER_PAPER_HANDOFF_V1',dry_run=True,
            candidate_runtime=r.RUNTIME_SHA,catalog_digest=r.CATALOG_SHA,scope_digest=digest,
            ledger_digest=native_ledger_binding(),nonce='a'*64,expires_ms=time_ns()//1_000_000+30_000)
        consumed=[]
        def inert(image, now, quarantine, prepare, *, destination):
            self.assertEqual(destination,(scope,tuple(mount)))
            factory=ScopedSeedFactory(review_catalog=Path('/opt/c11-reviewed-seeds'),
                review_pin=r.CATALOG_SHA,runtime_manifest_sha=r.RUNTIME_SHA,
                expected_manifest_sha=r.RUNTIME_SHA,isolated_test=True)
            with PaperState() as writer:
                revoke=factory.activate(writer)
                try:
                    proof=prepare(factory)
                    consumed.append(proof.consume(writer))
                    with self.assertRaises(BlockingIOError):
                        with PaperState(): pass
                finally: revoke()
            return 0
        # Only substitute outside fixture boundaries. Actual embedded worker
        # entry, paper envelope scope, one-shot binding/consume and lock are run.
        # Read-only host handoff mounting and final image check are separate proofs.
        with patch.object(r,'_read_detached_paper_envelope',return_value=doc), \
             patch.object(r,'_check_paper_destination_feed'), \
             patch.object(r,'check',return_value='fixture-already-verified-image'), \
             patch.object(r,'_activate_verified',side_effect=inert):
            self.assertEqual(r.activate_detached_docker_paper(),0)
        self.assertEqual(len(consumed),1)
        self.assertEqual(ledger.read_bytes(),previous)
if __name__=='__main__': unittest.main()
