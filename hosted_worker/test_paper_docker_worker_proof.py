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


    def test_detached_host_mount_is_exclusive_and_never_falls_back(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest.mock import Mock
        import release_stage
        legacy, standing=Mock(return_value=2), Mock(return_value=2)
        with patch.object(release_stage,'activate_detached_docker_paper',return_value=73) as detached:
            self.assertEqual(release_stage.dispatch_entry([],legacy,standing,
                standing_required=False,detached_paper=True),73)
            detached.assert_called_once_with()
            with redirect_stderr(StringIO()):
                for args, standing_flag, baked in ((['--activate'],False,None),
                    ([],True,None),([],False,'a'*64)):
                    self.assertEqual(release_stage.dispatch_entry(args,legacy,standing,
                        standing_required=standing_flag,docker_pin=baked,detached_paper=True),2)
            detached.assert_called_once_with()
            legacy.assert_not_called()
            standing.assert_not_called()


    def test_detached_envelope_requires_separate_readonly_mount(self):
        from pathlib import Path
        from unittest.mock import Mock
        import release_stage
        path=release_stage.PAPER_HOST_MOUNT
        record={'status':'fixture'}
        get=Mock(return_value=(record,b'fixture'))
        ro=f'23 9 0:42 / {path} ro,nosuid,nodev - ext4 /dev/test rw'
        rw=ro.replace(' ro,nosuid,nodev',' rw,nosuid,nodev')
        nested=ro.replace(path,path+'/shadow')
        with patch.object(release_stage,'_read_standing_record',get):
            for mountinfo in ('',rw,ro+'\n'+ro,ro+'\n'+nested):
                with self.subTest(mountinfo=mountinfo),patch.object(Path,'read_text',return_value=mountinfo):
                    with self.assertRaisesRegex(PermissionError,'HOST_MOUNT_REQUIRED'):
                        release_stage._read_detached_paper_envelope()
            get.assert_not_called()
            with patch.object(Path,'read_text',return_value=ro):
                self.assertEqual(release_stage._read_detached_paper_envelope(),record)
            get.assert_called_once_with(path,'docker_paper_handoff.json',8192,must_be_root=True)


    def test_optional_opg_review_absent_in_normal_packaged_worker(self):
        import release_stage
        from types import SimpleNamespace
        self.assertIsNone(release_stage._installed_optional_opg_review(SimpleNamespace(),1000))
        with patch('reviewed_opg_selector.installed_review') as check:
            pin='d'*64
            provided=SimpleNamespace(OPG_REVISION_REVIEW_SHA=pin)
            self.assertIs(release_stage._installed_optional_opg_review(provided,1000),
                          check.return_value)
            check.assert_called_once_with(pin,release_stage.RUNTIME_SHA,1000)


if __name__=='__main__':
    from unittest import main
    main()
