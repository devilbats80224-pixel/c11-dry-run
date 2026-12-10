"""Exercise the original native singleton writer on an isolated Docker paper volume."""
from contextlib import ExitStack
from pathlib import Path
import os
from unittest import TestCase, main

from binding import Hold,canonical
from one_shot import DockerPaperOneShot,native_ledger_binding
from outer_seed_lock import ScopedSeedFactory,mode
from paper_runtime import PaperState


class DockerPaperNativeLockTest(TestCase):
    def test_two_release_handoffs_share_one_canonical_ledger_and_reject_second_writer(self):
        root=Path('/c11-paper')
        self.assertEqual(mode(),'tmpfs')  # This fixture never touches the incumbent.
        self.assertEqual(os.getuid(),1000)
        ledger=root/'trades.c11.paper.sqlite'
        self.assertFalse(ledger.exists())
        with PaperState():
            with ledger.open('xb') as stream:
                stream.write(b'isolated paper ledger identity only')
        held=native_ledger_binding()
        for version,nonce in (('1','a'),('2','b')):
            manifest=version*64
            scope=ScopedSeedFactory(review_catalog=Path('/opt/c11-reviewed-seeds'),
                review_pin='c'*64,runtime_manifest_sha=manifest,expected_manifest_sha=manifest,
                isolated_test=True)
            with PaperState() as writer, ExitStack() as done:
                done.callback(scope.activate(writer))
                with self.assertRaises(BlockingIOError):
                    with PaperState():
                        self.fail('A second native writer acquired the same lock.')
                record=dict(schema='C11_DOCKER_PAPER_HANDOFF_V1',dry_run=True,
                    candidate_runtime=manifest,catalog_digest='c'*64,scope_digest='d'*64,
                    ledger_digest=held,nonce=nonce*64,expires_ms=2000)
                proof=DockerPaperOneShot(scope,canonical(record),manifest,'c'*64,
                                        lambda:1000,'d'*64)
                wrong=dict(record,ledger_digest='0'*64)
                with self.assertRaisesRegex(Hold,'C11_DOCKER_PAPER_HANDOFF_LEDGER_MISMATCH'):
                    DockerPaperOneShot(scope,canonical(wrong),manifest,'c'*64,
                                      lambda:1000,'d'*64).consume(writer)
                self.assertEqual(len(proof.consume(writer)),64)
                with self.assertRaisesRegex(Hold,'C11_AUTHORIZATION_ALREADY_USED_OR_UNCERTAIN'):
                    proof.consume(writer)
        self.assertEqual(native_ledger_binding(),held)
        self.assertEqual(ledger.read_bytes(),b'isolated paper ledger identity only')
        self.assertEqual(len(list(root.glob('*.consumed'))),2)

    def test_isolated_history_child_imports_pinned_dependencies_before_its_refusal(self):
        import subprocess
        import sys
        for role in ('guarded_owner_child','shared_history_child'):
            script="import runpy,sys; runpy.run_path(sys.argv[1]); from history_startup_receipt import require_docker_paper_child_parent; require_docker_paper_child_parent((2,1000,2000))"
            p=subprocess.run([sys.executable,'-I','-B','-c',script,
                              '/opt/c11_owned_modules/'+role+'.py'],
                             capture_output=True,check=False,timeout=10)
            self.assertNotEqual(p.returncode,0)
            self.assertNotIn(b'ModuleNotFoundError',p.stderr)
            self.assertIn(b'C11_HISTORY_CHILD_NO_AUTHORIZED_RELEASE',p.stderr)

    def test_z_consumed_docker_proof_reaches_the_prepared_history_constructor(self):
        from hashlib import sha256
        from types import SimpleNamespace
        from unittest.mock import patch
        from history_factory_admission import FactoryAdmission
        from history_startup_receipt import consume_then_publish, require_docker_paper_child_parent
        import prepared_owner_history as history
        from c11_v4_pin import REVIEWED_SCOPE
        from stage_pin import CATALOG_SHA
        from time import time_ns,monotonic_ns

        root=Path('/c11-paper')
        self.assertEqual(mode(),'tmpfs')
        ledger=root/'trades.c11.paper.sqlite'
        ledger.touch(mode=0o600)
        (root/'causal-candles.sqlite').touch(mode=0o600)
        manifest=sha256(Path('/opt/c11_owned_modules/release_stage_runtime.json').read_bytes()).hexdigest()
        scope=ScopedSeedFactory(review_catalog=Path('/opt/c11-reviewed-seeds'),
            review_pin=CATALOG_SHA,runtime_manifest_sha=manifest,expected_manifest_sha=manifest,isolated_test=True)
        scope_hash=sha256(canonical(dict(runtime_scope=REVIEWED_SCOPE,history_quarantine=[]))).hexdigest()
        run=SimpleNamespace(worker=SimpleNamespace(freqtrade=object()),wall=lambda:1000,
                            plan=SimpleNamespace(mono=lambda:0))
        class HistoryConstructorReached(Exception):
            pass
        with PaperState() as writer, ExitStack() as done:
            done.callback(scope.activate(writer))
            admission=FactoryAdmission(manifest)
            record=dict(schema='C11_DOCKER_PAPER_HANDOFF_V1',dry_run=True,
                candidate_runtime=manifest,catalog_digest=CATALOG_SHA,scope_digest=scope_hash,
                ledger_digest=native_ledger_binding(),nonce='7'*64,expires_ms=time_ns()//1_000_000+10_000)
            one=DockerPaperOneShot(scope,canonical(record),manifest,CATALOG_SHA,
                lambda:time_ns()//1_000_000,scope_hash)
            receipt=consume_then_publish(one,writer,done,admission)
            with patch.object(history.stage_pin,'AUTH_SHA',None), patch.object(history,'CurrentHistory',side_effect=HistoryConstructorReached):
                with self.assertRaises(ValueError):
                    history.BoundOwnerHistory(run,receipt,verified_quarantine=())
                self.assertIs(admission.claim(),receipt)
                with self.assertRaises(HistoryConstructorReached):
                    history.BoundOwnerHistory(run,receipt,verified_quarantine=())
            # The child additionally checks live parent identity and the
            # exact consumed marker, not just that its socket looks local.
            full=dict(schema='C11_DOCKER_PAPER_ENVELOPE_V1',paper_record=record,
                      history_quarantine=[])
            started=monotonic_ns()*os.sysconf('SC_CLK_TCK')//1_000_000_000-os.sysconf('SC_CLK_TCK')*5
            original_bytes,original_text=Path.read_bytes,Path.read_text
            def proc_bytes(path):
                if str(path)=='/proc/1/cmdline':
                    return b'python\0-B\0/opt/c11_owned_modules/release_stage.py\0'
                return original_bytes(path)
            def proc_text(path,*args,**kwargs):
                if str(path)=='/proc/1/stat':
                    return '1 (python) '+' '.join(['0']*19+[str(started)])
                return original_text(path,*args,**kwargs)
            with patch('os.getppid',return_value=1), patch.object(Path,'read_bytes',proc_bytes), patch.object(Path,'read_text',proc_text), patch('stage_pin.AUTH_SHA',None), patch('release_stage._read_detached_paper_envelope',return_value=full) as detach:
                require_docker_paper_child_parent((1,1000,2000))
                with self.assertRaises(ValueError):
                    require_docker_paper_child_parent((2,1000,2000))
                detach.return_value=dict(full,paper_record=dict(record,nonce='8'*64))
                with self.assertRaises(ValueError):
                    require_docker_paper_child_parent((1,1000,2000))
                from docker_observer import binding_for
                mount=(900,1001,900,1002)
                target_scope=dict(REVIEWED_SCOPE, publication_binding=binding_for(mount), generation_floor=7)
                target_digest=sha256(canonical(dict(runtime_scope=target_scope,history_quarantine=[]))).hexdigest()
                target_record=dict(record,nonce='9'*64,scope_digest=target_digest,expires_ms=time_ns()//1_000_000+10_000)
                DockerPaperOneShot(scope,canonical(target_record),manifest,CATALOG_SHA,
                    lambda:time_ns()//1_000_000,target_digest).consume(writer)
                detach.return_value=dict(schema='C11_DOCKER_PAPER_ENVELOPE_V2',
                    history_quarantine=[],paper_record=target_record,
                    destination_profile=dict(publication_mount=list(mount),generation_floor=7))
                with patch('release_stage._check_paper_destination_feed') as verify:
                    require_docker_paper_child_parent((1,1000,2000))
                    verify.assert_called_once_with(mount,7,require_fresh=False)
                    # A v3 operator proof signs the exact held-resume data too.
                    # Child authorization must derive that same scope, not v2's.
                    destination=dict(publication_mount=list(mount),generation_floor=7)
                    resume=dict(schema='C11_REVIEWED_HELD_RESUME_V1',trade_id=7,
                                binding='a'*64,incumbent_hash='b'*64,
                                missed_close=900_000,missed_low=1.,proved_state='synthetic',
                                not_before=960_000,expires_ms=1_020_000)
                    signed_scope=sha256(canonical(dict(runtime_scope=target_scope,
                        history_quarantine=[],held_resume=resume))).hexdigest()
                    v3_record=dict(target_record,nonce='e'*64,scope_digest=signed_scope)
                    DockerPaperOneShot(scope,canonical(v3_record),manifest,CATALOG_SHA,
                        lambda:time_ns()//1_000_000,signed_scope).consume(writer)
                    detach.return_value=dict(schema='C11_DOCKER_PAPER_ENVELOPE_V3',
                        history_quarantine=[],paper_record=v3_record,
                        destination_profile=destination,held_resume=resume)
                    require_docker_paper_child_parent((1,1000,2000))
                    detach.return_value['held_resume']=dict(resume,trade_id=8)
                    with self.assertRaisesRegex(ValueError,'C11_HISTORY_CHILD_NO_AUTHORIZED_RELEASE'):
                        require_docker_paper_child_parent((1,1000,2000))
                    detach.return_value['held_resume']=resume
                    detach.return_value['destination_profile']['generation_floor']=8
                    with self.assertRaises(ValueError):
                        require_docker_paper_child_parent((1,1000,2000))
                detach.side_effect=PermissionError('untrusted mount')
                with self.assertRaises(ValueError):
                    require_docker_paper_child_parent((1,1000,2000))


if __name__=='__main__':
    main()
