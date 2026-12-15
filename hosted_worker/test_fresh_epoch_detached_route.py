"""Actual detached parent routing must never fall back to resume."""
from pathlib import Path
import sys
from unittest import TestCase, mock
sys.path[:0] = [str(Path(__file__).resolve().parent / 'source/c11_owned_modules'),
                str(Path(__file__).resolve().parent / 'source/c11_worker')]
from binding import Hold
import release_stage

class FreshDetachedRoute(TestCase):
    def test_fresh_envelope_never_enters_resume_or_default(self):
        fresh = {'schema': 'C11_DOCKER_FRESH_REVIEW_V1'}
        with mock.patch.object(release_stage, '_review_detached_fresh', side_effect=Hold('fresh review')) as check, \
             mock.patch.object(release_stage, '_paper_envelope_scope', side_effect=AssertionError('resume called')):
            with self.assertRaisesRegex(Hold, 'fresh review'):
                release_stage._run_docker_paper_envelope(fresh, detached=True)
            check.assert_called_once_with(fresh)

    def test_inline_mount_cannot_select_fresh_envelope(self):
        fresh = {'schema': 'C11_DOCKER_FRESH_REVIEW_V1'}
        with mock.patch.object(release_stage, '_review_detached_fresh') as check:
            with self.assertRaisesRegex(PermissionError, 'C11_FRESH_DETACHED_MOUNT_REQUIRED'):
                release_stage._run_docker_paper_envelope(fresh, detached=False)
            check.assert_not_called()

    def test_exact_new_route_refuses_without_independent_installed_trust(self):
        fresh = dict(schema='C11_DOCKER_FRESH_REVIEW_V1', expected={},ticket='00',
                     signature='00',old_backup_receipt={},publication_mount=[])
        with mock.patch('stage_pin.FRESH_TRUST_SHA', None, create=True), \
             mock.patch.object(release_stage, '_read_standing_record', side_effect=AssertionError('untrusted reads')):
            with self.assertRaisesRegex(Hold, 'C11_FRESH_DETACHED_TRUST_NOT_ENROLLED'):
                release_stage._run_docker_paper_envelope(fresh, detached=True)
