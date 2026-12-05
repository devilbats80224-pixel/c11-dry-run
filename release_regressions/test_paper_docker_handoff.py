"""Only the explicitly approved paper-only Docker path can bypass extra release signing."""
import unittest
from unittest.mock import Mock

from host_release_readiness import ReadinessError

class DockerPaperHandoffTests(unittest.TestCase):
    def test_two_approved_paper_images_use_same_docker_path_without_signing(self):
        from paper_docker_handoff import verified_handoff
        scope = {'publication_binding': 'fixture'}
        before = {'state': 'EXACT_READONLY_RESTORE', 'source_db_versions_stable': True,
                  'open': 1, 'orders_open': 0, 'unconfirmed': 0, 'ledger_binding': 'a'*64,
                  'held_position_fingerprint': 'b'*64,
                  'restored_full_logical_hashes': dict.fromkeys(('trades.c11.paper.sqlite','intents.sqlite'),'c'*64)}
        known = lambda c: 'sha256:'+c*64
        offline = {'state': 'NATIVE_OFFLINE_STARTUP_VERIFIED', 'scope': scope, 'dry_run': True}
        confirm_authority = Mock(return_value=True)
        verify_scope = Mock(return_value=scope)
        for candidate, parent in (('d','e'),('f','d')):
            ci={'state':'CHECKS_VERIFIED_NOT_AUTHORIZED','verified_local_image_id':known(candidate),
                'merged':candidate*40,
                'attestation':'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED'}
            outcome=verified_handoff(ci, before, before, known(parent), dict(offline,image=known(candidate)),
                                     read_scope=verify_scope, authorizes=confirm_authority)
            self.assertEqual(outcome['image'],known(candidate))
            self.assertEqual(outcome['open'],1)
        self.assertEqual(confirm_authority.call_count,2)
        with self.assertRaisesRegex(ReadinessError, 'C11_HOST_PAPER_CHANGED_BEFORE_START'):
            verified_handoff(ci, before, dict(before,ledger_binding='0'*64), known('d'),
                             dict(offline,image=known('f')), read_scope=verify_scope,
                             authorizes=confirm_authority)
        with self.assertRaises(ReadinessError):
            verified_handoff(ci, before, dict(before,orders_open=1), known('d'),dict(offline,image=known('f')),
                             read_scope=verify_scope, authorizes=confirm_authority)
        with self.assertRaises(ReadinessError):
            verified_handoff(ci, before, before, known('d'),dict(offline,image=known('f'),dry_run=False),
                             read_scope=verify_scope, authorizes=confirm_authority)
        with self.assertRaises(ReadinessError):
            verified_handoff(ci, before, before, known('d'),dict(offline,image=known('f')),
                             read_scope=verify_scope, authorizes=lambda _: False)
