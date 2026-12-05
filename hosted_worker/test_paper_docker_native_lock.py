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


if __name__=='__main__':
    main()
