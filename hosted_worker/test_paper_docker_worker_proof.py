"""Fixed simulation artifacts are always tied to native catalog, scope and ledger."""
from unittest import TestCase
from unittest.mock import patch

from binding import Hold, canonical


class DockerWorkerProofTest(TestCase):
    def test_fixed_packaged_paper_record_is_not_a_general_authorization_flag(self):
        from one_shot import DockerPaperOneShot
        import one_shot

        for v in ('a', 'b'):
            record=dict(schema='C11_DOCKER_PAPER_HANDOFF_V1', dry_run=True,
                        candidate_runtime=v*64, catalog_digest='c'*64, scope_digest='d'*64,
                        ledger_digest='e'*64, nonce=v*64, expires_ms=2000)
            with patch.object(one_shot, 'native_ledger_binding', return_value='e'*64):
                proof=DockerPaperOneShot(None, canonical(record), v*64, 'c'*64,
                                       lambda: 1000, 'd'*64)
                proof._check_current()
                proof._check_binding()
                for changed in (dict(dry_run=False),dict(candidate_runtime='0'*64),
                                dict(catalog_digest='0'*64),dict(scope_digest='0'*64),
                                dict(ledger_digest='0'*64),dict(expires_ms=1000),
                                dict(extra='not allowed')):
                    with self.subTest(changed=changed), self.assertRaises(Hold):
                        invalid=DockerPaperOneShot(None,canonical(dict(record,**changed)),v*64,
                                                  'c'*64,lambda: 1000,'d'*64)
                        invalid._check_current()
                        invalid._check_binding()

    def test_default_denial_and_exclusive_fixed_entry_selection(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest.mock import Mock
        import release_stage
        legacy, standing=Mock(return_value=2), Mock(return_value=2)
        with patch.object(release_stage,'activate_docker_paper',return_value=73) as fixed:
            self.assertEqual(release_stage.dispatch_entry([], legacy, standing,
                                                          standing_required=False),2)
            legacy.assert_called_once_with()
            fixed.assert_not_called()
            self.assertEqual(release_stage.dispatch_entry([], legacy, standing,
                standing_required=False,docker_pin='d'*64),73)
            fixed.assert_called_once_with('d'*64)
            with redirect_stderr(StringIO()):
                self.assertEqual(release_stage.dispatch_entry([],legacy,standing,
                                  standing_required=True,docker_pin='d'*64),2)
                self.assertEqual(release_stage.dispatch_entry(['--activate'],legacy,standing,
                                  standing_required=False,docker_pin='d'*64),2)
                self.assertEqual(fixed.call_count,1)


if __name__=='__main__':
    from unittest import main
    main()
