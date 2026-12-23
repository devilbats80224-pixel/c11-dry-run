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


class InitialOrdinaryPublicationExpiry(TestCase):
    def test_genuine_new_generation_only_and_bounded(self):
        from types import SimpleNamespace
        from docker_observer import CaptureBridge,FirstCaptureLeaseExpired,NewCaptureGenerationPending
        from docker_c11_intake import first_supervisor_observation
        from bridge_protocol import Refused
        for scenario in ('fresh','same','new-expired','bad-proof','old-expired'):
            with self.subTest(scenario=scenario):
                bridge=CaptureBridge.__new__(CaptureBridge)
                bridge.first_retry_after=None
                bridge.initial_capture_retry_allowed=False
                tick=[0]
                calls=[]
                feed=SimpleNamespace(pipe=bridge,generation_floor=22)
                def read():
                    calls.append(bridge.first_retry_after)
                    if len(calls)==1:raise FirstCaptureLeaseExpired(22)
                    if scenario=='same':raise NewCaptureGenerationPending()
                    if scenario=='new-expired':raise FirstCaptureLeaseExpired(23)
                    if scenario=='bad-proof':raise Refused('C11_DOCKER_PUBLICATION_INVALID')
                    if len(calls)==2:
                        if scenario=='old-expired':raise Refused('C11_DOCKER_EXPIRED')
                        raise NewCaptureGenerationPending()
                    feed.generation_floor=23
                    return ('new verified only',)
                feed.read=read
                def pause(s):tick[0]+=s
                if scenario in ('fresh','old-expired'):
                    self.assertEqual(first_supervisor_observation(feed,monotonic=lambda:tick[0],pause=pause),
                                     ('new verified only',))
                    self.assertEqual(calls,[None,22,22])
                elif scenario=='same':
                    with self.assertRaisesRegex(Refused,'C11_DOCKER_INITIAL_CAPTURE_RETRY_EXPIRED'):
                        first_supervisor_observation(feed,monotonic=lambda:tick[0],pause=pause)
                    self.assertEqual(tick[0],65)
                else:
                    with self.assertRaises(Refused):
                        first_supervisor_observation(feed,monotonic=lambda:tick[0],pause=pause)
                    self.assertEqual(calls,[None,22])
                self.assertIsNone(bridge.first_retry_after)
                self.assertIs(bridge.initial_capture_retry_allowed,False)

    def test_same_generation_does_not_touch_observer_or_durable_history(self):
        from unittest.mock import Mock
        from docker_observer import CaptureBridge,LoopbackBridge,NewCaptureGenerationPending
        bridge=CaptureBridge.__new__(CaptureBridge)
        bridge.ready=True
        bridge.pending={'op':'READ_C11_V2'}
        bridge.first_retry_after=22
        bridge.obs=Mock()
        bridge.classification=lambda:None
        bridge.db_held=False
        with patch.object(LoopbackBridge,'receive',return_value={'generation':22}),self.assertRaises(
                NewCaptureGenerationPending):
            bridge.receive(2)
        bridge.obs.capture.assert_not_called()
        bridge.obs.unavailable.assert_not_called()

    def test_observer_real_refusal_type_carries_only_generation(self):
        from unittest.mock import Mock
        from bridge_protocol import Refused
        from docker_observer import CaptureBridge,FirstCaptureLeaseExpired,LoopbackBridge
        bridge=CaptureBridge.__new__(CaptureBridge)
        bridge.ready=True
        bridge.pending={'op':'READ_C11_V2'}
        bridge.first_retry_after=None
        bridge.initial_capture_retry_allowed=True
        bridge.obs=Mock()
        bridge.classification=lambda:None
        bridge.db_held=False
        bridge.obs.capture.side_effect=Refused('C11_DOCKER_OBSERVER_CAPTURE_EXPIRED')
        with patch.object(LoopbackBridge,'receive',return_value={'generation':23}):
            with self.assertRaises(FirstCaptureLeaseExpired) as caught:
                bridge.receive(2)
        self.assertEqual(caught.exception.generation,23)
        bridge.obs.unavailable.assert_called_once_with('INPUT_UNAVAILABLE')


if __name__=='__main__':
    from unittest import main
    main()
