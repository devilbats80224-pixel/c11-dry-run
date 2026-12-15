"""Trusted GitHub and package/tree evidence, not operator authorization."""
import io
import json
import tarfile
from hashlib import sha256
import unittest
import zipfile
from host_release_readiness import verify, ReadinessError, verify_local_image, package_image_id, package_manifest_id

HEAD='1'*40
MAIN='2'*40
TREE='a'*40
TEST_MERGE='3'*40
NAMES=('Portable checks (no full Worker replay)','ARM64 full C11 Worker replay')
PR={'state':'MERGED','baseRefName':'main','headRefOid':HEAD,'mergeCommit':{'oid':MAIN}}
JOBS=[{'name':x,'status':'completed','conclusion':'success'} for x in NAMES]
RUN={'headSha':HEAD,'event':'pull_request','status':'completed','conclusion':'success','jobs':JOBS}

class TestHostProof(unittest.TestCase):
    def test_keyless_provenance_never_substitutes_for_paper_approval(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import subprocess
        from host_release_readiness import verify_github_provenance

        with TemporaryDirectory() as tmp:
            artifact=Path(tmp).resolve()/'sealed.zip'
            artifact.write_bytes(b'already fetched exact GitHub artifact')
            checked=dict(state='CHECKS_VERIFIED_NOT_AUTHORIZED', merged=MAIN,
                         github_artifact_digest='sha256:'+sha256(artifact.read_bytes()).hexdigest())
            tool='/opt/homebrew/bin/gh'
            signer='7'*40
            with patch('host_release_readiness.command', return_value='verified') as run:
                self.assertEqual(verify_github_provenance(checked,artifact,signer,gh_cli=tool),
                                'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED')
                args=run.call_args.args
                self.assertEqual(args[0],tool)
                for flag,arg in (('--source-digest',MAIN),('--source-ref','refs/heads/main'),
                                 ('--signer-digest',signer)):
                    self.assertEqual(args[args.index(flag)+1],arg)
                self.assertIn('--deny-self-hosted-runners',args)
            with patch('host_release_readiness.command', side_effect=subprocess.CalledProcessError(1,'gh')):
                with self.assertRaisesRegex(ReadinessError,'ATTESTATION_NOT_VERIFIED'):
                    verify_github_provenance(checked,artifact,signer,gh_cli=tool)
            with patch('host_release_readiness.command') as run:
                with self.assertRaises(ReadinessError):
                    verify_github_provenance(checked,artifact,'main',gh_cli=tool)
                with self.assertRaises(ReadinessError):
                    verify_github_provenance(dict(checked,state='success'),artifact,signer,gh_cli=tool)
                with self.assertRaises(ReadinessError):
                    verify_github_provenance(checked,artifact,signer,gh_cli='gh')
                run.assert_not_called()
            with patch('host_release_readiness.command', side_effect=lambda *_: artifact.write_bytes(b'swap')):
                with self.assertRaisesRegex(ReadinessError,'ATTESTATION_ARTIFACT_CHANGED'):
                    verify_github_provenance(checked,artifact,signer,gh_cli=tool)

    def test_fresh_linux_host_attested_bytes_without_enrollment(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from host_release_readiness import verify_fresh_host_payload
        from package_a1_fresh_boot import build

        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            boot=root/'a1-fresh-boot.pyz'
            supervisor=root/'a1-fresh-supervise.pyz'
            build(boot)
            build(supervisor, supervisor=True)
            bodies={boot.name:boot.read_bytes(),supervisor.name:supervisor.read_bytes(),
                    'image.tar.gz':b'OCI','image.iid':b'expected','runtime.sha':b'pin',
                    'source.sha':(HEAD+'\n').encode(),'input.tgz':b'paper','warm-input.tgz':b'warm'}
            seal=''.join(f'{sha256(value).hexdigest()}  {name}\n' for name,value in bodies.items())
            artifact=root/'sealed.zip'
            for mode in ('ok','tampered','extra','wrong-source'):
                with zipfile.ZipFile(artifact,'w') as zipped:
                    for name,value in bodies.items():
                        if mode=='tampered' and name==boot.name:
                            value=b'substitute after manifest'
                        zipped.writestr(name,value)
                    zipped.writestr('SHA256SUMS',seal)
                    if mode=='extra':
                        zipped.writestr('registration.json',b'{}')
                checked=dict(state='CHECKS_VERIFIED_NOT_AUTHORIZED',merged=MAIN,
                    packaged_source=('7'*40 if mode=='wrong-source' else HEAD),
                    github_artifact_digest='sha256:'+sha256(artifact.read_bytes()).hexdigest())
                with patch('host_release_readiness.command',return_value='verified'):
                    if mode=='ok':
                        out=verify_fresh_host_payload(checked,artifact,'8'*40,gh_cli='/usr/bin/gh')
                        self.assertEqual(out['state'],'A1_FRESH_HOST_PAYLOAD_VERIFIED_NOT_AUTHORIZED')
                        self.assertEqual(out['readback']['launcher_sha256'],sha256(bodies[boot.name]).hexdigest())
                        self.assertEqual(out['readback']['supervisor_sha256'],sha256(bodies[supervisor.name]).hexdigest())
                    else:
                        with self.assertRaisesRegex(ReadinessError,'C11_A1_FRESH_HOST_'):
                            verify_fresh_host_payload(checked,artifact,'8'*40,gh_cli='/usr/bin/gh')

    def test_mac_provenance_cannot_reuse_worker_signer_or_predicate(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from host_release_readiness import verify_github_provenance, MAC_PROVENANCE_TYPE

        with TemporaryDirectory() as tmp:
            artifact=Path(tmp).resolve()/'sealed.zip'
            artifact.write_bytes(b'tested Mac candidate')
            staged=dict(state='MAC_STAGING_CHECKS_VERIFIED_NOT_AUTHORIZED',merged=MAIN,
                        github_artifact_digest='sha256:'+sha256(artifact.read_bytes()).hexdigest())
            kw=dict(gh_cli='/opt/homebrew/bin/gh',staging_mac=True)
            with patch('host_release_readiness.command') as run:
                with self.assertRaisesRegex(ReadinessError,'CI_EVIDENCE_REQUIRED'):
                    verify_github_provenance(dict(staged,state='CHECKS_VERIFIED_NOT_AUTHORIZED'),
                                            artifact,'7'*40,**kw)
                run.assert_not_called()
                self.assertEqual(verify_github_provenance(staged,artifact,'7'*40,**kw),
                                 'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED')
                self.assertIn(MAC_PROVENANCE_TYPE,run.call_args.args)
                self.assertTrue(any(x.endswith('/c11-mac-provenance-signer.yml') for x in run.call_args.args))

    def test_keyless_publisher_will_not_attest_pr_or_stale_artifact(self):
        from host_release_readiness import provenance_subject, PROVENANCE_CHECKS
        current=dict(merged=MAIN,pr=196,run=2)
        jobs=[dict(name=name,status='completed',conclusion='success') for name in PROVENANCE_CHECKS]
        run=dict(RUN,jobs=jobs)
        entry=dict(id=5,name='c11-arm64-replay-image',digest='sha256:'+'7'*64,
                   size_in_bytes=404,expired=False,workflow_run={'id':2})
        args=(MAIN,current,PR,run)
        def check(*candidate, list_=None):
            return provenance_subject(*(candidate or args),
                list_ if list_ is not None else dict(total_count=1,artifacts=[entry]))
        self.assertEqual(check(),entry)
        for case in (
            ('a'*40,current,PR,run),
            (MAIN,current,dict(PR,state='OPEN'),run),
            (MAIN,current,PR,dict(run,headSha='f'*40)),
            (MAIN,current,PR,dict(run,jobs=jobs[:-1])),
        ):
            with self.assertRaises(ReadinessError):check(*case)
        for artifact in (dict(entry,expired=True),dict(entry,workflow_run={'id':3}),
                         dict(entry,digest='latest'),dict(entry,size_in_bytes=2**31)):
            with self.assertRaises(ReadinessError):check(list_=dict(total_count=1,artifacts=[artifact]))

    def test_mac_staging_subject_requires_exact_protected_merge_and_tested_artifact(self):
        from host_release_readiness import provenance_subject, PROVENANCE_CHECKS

        current=dict(merged=MAIN,pr=196,run=2)
        jobs=[dict(name=name,status='completed',conclusion='success') for name in PROVENANCE_CHECKS]
        run=dict(RUN,jobs=jobs)
        mac=dict(id=6,name='c11-macos-policy-staging-unsigned',digest='sha256:'+'6'*64,
                 size_in_bytes=405,expired=False,workflow_run={'id':2,'head_sha':HEAD})
        worker=dict(mac,id=7,name='c11-arm64-replay-image')
        def check(a, pr=PR):
            return provenance_subject(MAIN,current,pr,run,
                    {'total_count':2,'artifacts':[worker,a]},staging_mac=True)
        self.assertEqual(check(mac),mac)
        for bad in (dict(mac,workflow_run={'id':2,'head_sha':'e'*40}),
                    dict(mac,workflow_run={'id':9,'head_sha':HEAD}),
                    dict(mac,expired=True),dict(mac,size_in_bytes=8_388_609)):
            with self.assertRaises(ReadinessError):check(bad)
        with self.assertRaises(ReadinessError):check(mac,dict(PR,state='OPEN'))

    def test_mac_pin_does_not_follow_each_new_main_commit(self):
        from pathlib import Path
        import re
        from host_release_readiness import PROVENANCE_SIGNER_WORKFLOW
        root=Path(__file__).resolve().parents[1]
        flow=root/'.github/workflows'
        caller=(flow/'c11-release-provenance.yml').read_text()
        signer=(flow/PROVENANCE_SIGNER_WORKFLOW).read_text()
        self.assertRegex(caller,r'uses: devilbats80224-pixel/c11-dry-run/\.github/workflows/'+
                         re.escape(PROVENANCE_SIGNER_WORKFLOW)+r'@[0-9a-f]{40}\n')
        self.assertNotIn('uses: actions/attest@',caller)
        self.assertIn('workflow_call:',signer)
        self.assertNotIn('inputs:',signer)
        self.assertIn('github.ref_protected',signer)
        self.assertRegex(signer,r'(?m)^ +ref: [0-9a-f]{40}$')
        self.assertIn('prepare_github_release_provenance.py',signer)
        self.assertIn('subject-digest: ${{ needs.subject.outputs.digest }}',signer)

    def test_checked_pr_and_same_packaged_tree(self):
        self.assertEqual(verify(PR,RUN,NAMES,HEAD,MAIN,TEST_MERGE,TEST_MERGE,TREE,TREE),
                         {
                            'state':'CHECKS_VERIFIED_NOT_AUTHORIZED',
                            'head':HEAD,'merged':MAIN,'tree':TREE,
                            'required':sorted(NAMES),
                         })
    def test_config_and_manifest_independently_pin_the_local_image(self):
        config='sha256:'+'8'*64
        media='application/vnd.oci.image.manifest.v1+json'
        manifest=json.dumps({'mediaType':media,'config':{'digest':config}}).encode()
        iid='sha256:'+sha256(manifest).hexdigest()
        for blob in (manifest,manifest.replace(b'8',b'9')):
            docker_archive=io.BytesIO()
            with tarfile.open(fileobj=docker_archive,mode='w:gz') as tar:
                index=json.dumps({'manifests':[{'mediaType':media,'digest':iid,'size':len(manifest)}]}).encode()
                for name, data in [('index.json',index),('blobs/'+iid.replace(':','/'),blob)]:
                    info=tarfile.TarInfo(name);info.size=len(data)
                    tar.addfile(info,io.BytesIO(data))
            archive=io.BytesIO()
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('image.iid',config)
                z.writestr('image.tar.gz',docker_archive.getvalue())
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(package_image_id(z),config)
                if blob!=manifest:
                    with self.assertRaises(ReadinessError):
                        package_manifest_id(z,config)
                else:
                    self.assertEqual(package_manifest_id(z,config),iid)
        self.assertEqual(verify_local_image(config,iid,iid,[dict(Id=iid,Os='linux',Architecture='arm64',
                                                                  Descriptor={'digest':iid})]),iid)
        self.assertEqual(verify_local_image(config,iid,config,[dict(Id=config,Os='linux',Architecture='arm64')]),config)
        for requested, observed in (
            ('c11:latest',[dict(Id=iid,Os='linux',Architecture='arm64')]),
            (iid,[]),
            (iid,[dict(Id=config,Os='linux',Architecture='arm64')]),
            (iid,[dict(Id=iid,Os='linux',Architecture='amd64',Descriptor={'digest':iid})]),
            (iid,[dict(Id=iid,Os='linux',Architecture='arm64',Descriptor={'digest':config})]),
        ):
            with self.subTest(requested=requested,observed=observed), self.assertRaises(ReadinessError):
                verify_local_image(config,iid,requested,observed)

    def test_reject_absent_or_bad_embedded_image_id(self):
        for member,value in (('other','sha256:'+'8'*64),('image.iid','sha256:'+'x'*64)):
            archive=io.BytesIO()
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr(member,value)
            with zipfile.ZipFile(archive) as z, self.assertRaises(ReadinessError):
                package_image_id(z)

    def test_missing_duplicate_failed_or_skipped(self):
        for jobs in (JOBS[:1], JOBS+[JOBS[1]], [JOBS[0],dict(JOBS[1],conclusion='skipped')],
                     [JOBS[0],dict(JOBS[1],status='in_progress')]):
            with self.subTest(jobs=jobs), self.assertRaises(ReadinessError):
                verify(PR,dict(RUN,jobs=jobs),NAMES,HEAD,MAIN,TEST_MERGE,TEST_MERGE,TREE,TREE)
    def test_wrong_checked_head_or_wrong_runtime_source_tree(self):
        with self.assertRaises(ReadinessError):
            verify(PR,dict(RUN,headSha='f'*40),NAMES,HEAD,MAIN,TEST_MERGE,TEST_MERGE,TREE,TREE)
        with self.assertRaises(ReadinessError):
            verify(PR,RUN,NAMES,HEAD,MAIN,TEST_MERGE,'b'*40,TREE,TREE)
        with self.assertRaises(ReadinessError):
            verify(PR,RUN,NAMES,HEAD,MAIN,TEST_MERGE,TEST_MERGE,TREE,'b'*40)
    def test_require_expected_checked_commit_on_protected_main(self):
        with self.assertRaises(ReadinessError):
            verify(dict(PR,state='OPEN'),RUN,NAMES,HEAD,MAIN,TEST_MERGE,TEST_MERGE,TREE,TREE)
        with self.assertRaises(ReadinessError):
            verify(PR,RUN,(),HEAD,MAIN,TEST_MERGE,TEST_MERGE,TREE,TREE)

if __name__=='__main__':
    unittest.main()

class TestPaperSnapshotHandoff(unittest.TestCase):
    def test_does_not_presuppose_holding_count(self):
        from host_release_readiness import compare_paper_snapshot
        for n in (0,1,2,17):
            state={'ledger_binding':'1'*64,'held_position_fingerprint':'2'*64,
                   'open':n,'orders_open':0,'unconfirmed':0,'source_db_versions_stable':True,
                   'restored_full_logical_hashes':{'trades.c11.paper.sqlite':'3'*64,'intents.sqlite':'4'*64}}
            self.assertEqual(compare_paper_snapshot(state,dict(state)),n)

    def test_refuses_pending_intent_changed_state_or_wrong_ledger(self):
        from host_release_readiness import compare_paper_snapshot
        state={'ledger_binding':'1'*64,'held_position_fingerprint':'2'*64,
               'open':0,'orders_open':0,'unconfirmed':0,'source_db_versions_stable':True,
               'restored_full_logical_hashes':{'trades.c11.paper.sqlite':'3'*64,'intents.sqlite':'4'*64}}
        for update in ({'open':1},{'open':False},{'orders_open':1},{'unconfirmed':1},
                       {'ledger_binding':'5'*64},{'held_position_fingerprint':'6'*64},
                       {'source_db_versions_stable':False},
                       {'restored_full_logical_hashes':{'trades.c11.paper.sqlite':'7'*64,'intents.sqlite':'4'*64}}):
            with self.assertRaises(ReadinessError):
                compare_paper_snapshot(state,dict(state,**update))

class TestDynamicReleaseDiscovery(unittest.TestCase):
    def test_follows_two_different_main_versions_without_a_pinned_pr(self):
        from host_release_readiness import select_release
        for n in (11, 12):
            merged = ('a' if n==11 else 'b')*40
            head = ('c' if n==11 else 'd')*40
            pr={'number':n,'state':'closed','merged_at':'2026-12-03T02:00:00Z',
                'merge_commit_sha':merged,'base':{'ref':'main','repo':{'full_name':'devilbats80224-pixel/c11-dry-run'}},'head':{'sha':head}}
            run={'id':n*10,'event':'pull_request','head_sha':head,'path':'.github/workflows/c11-ci.yml',
                 'status':'completed','conclusion':'success'}
            self.assertEqual(select_release(merged,[pr],{'total_count':1,'workflow_runs':[run]}),(n,n*10))

    def test_does_not_fall_back_to_old_green_if_latest_is_red(self):
        from host_release_readiness import select_release
        pr={'number':11,'state':'closed','merged_at':'2026-12-03T02:00:00Z','merge_commit_sha':'a'*40,
            'base':{'ref':'main','repo':{'full_name':'devilbats80224-pixel/c11-dry-run'}},'head':{'sha':'b'*40}}
        run={'id':110,'event':'pull_request','head_sha':'b'*40,'path':'.github/workflows/c11-ci.yml',
             'status':'completed','conclusion':'success'}
        red=dict(run,id=111,conclusion='failure')
        for merged, prs, runs in (('a'*40,[pr],[run,red]),('c'*40,[pr],[run]),('a'*40,[pr,dict(pr,number=12)],[run])):
            with self.assertRaises(ReadinessError):
                select_release(merged,prs,{'total_count':len(runs),'workflow_runs':runs})

class TestReusableLaunchPlan(unittest.TestCase):
    def test_same_plan_accepts_two_distinct_qualified_releases_not_a_policy_enrollment(self):
        from host_release_readiness import plan_paper_launch
        state={'ledger_binding':'1'*64,'held_position_fingerprint':'2'*64,
               'open':0,'orders_open':0,'unconfirmed':0,'source_db_versions_stable':True,
               'restored_full_logical_hashes':{'trades.c11.paper.sqlite':'3'*64,'intents.sqlite':'4'*64}}
        for char in ('a','b'):
            image='sha256:'+char*64
            c={'state':'CHECKS_VERIFIED_NOT_AUTHORIZED','verified_local_image_id':image,'merged':char*40}
            proof=plan_paper_launch(c,state,dict(state),'sha256:'+'c'*64)
            self.assertEqual(proof,{'state':'PAPER_LAUNCH_PLAN_NOT_AUTHORIZED','image':image,
                                   'merged':char*40,'rollback':'sha256:'+'c'*64,'open':0})
            with self.assertRaises(ReadinessError):
                plan_paper_launch(dict(c,verified_local_image_id=None),state,dict(state),'sha256:'+'c'*64)

class TestMacStandingProvider(unittest.TestCase):
    def test_attach_awaits_owned_native_run_not_the_early_banner(self):
        import os
        from unittest.mock import patch
        import launcher_policy_relay as relay

        def event(state):
            return relay.frame(dict(schema='c11-reviewed-startup-info-v1',state=state))
        for tail, expected in (
            (b'', 'C11_HOST_NATIVE_RUN_NOT_ENTERED'),
            (event('NATIVE_RUN_ENTERED'), None),
            (event('NATIVE_RUN_ENTERED')+event('PAPER_STARTUP_REFUSED_OR_STOPPED'),
             'C11_HOST_NATIVE_START_REFUSED'),
        ):
            request, feed = os.pipe()
            read, reply = os.pipe()
            diagnostic, log = os.pipe()
            try:
                os.write(feed, relay.frame(dict(schema='C11_POLICY_PROBE_V1',
                                                challenge='a'*64,receipt_sha256='f'*64)))
                os.write(log,event('VERIFIED_FRESH_REVIEW_ENTERING_EXCLUSIVE_STATE')+tail)
                os.close(log)
                log = -1
                with patch.object(relay,'mac_system_policy_provider',
                                  return_value=(b'fixture',b'12345678')) as provider:
                    session = relay.MacStandingAttachSession('f'*64)
                    if expected is None:
                        session.await_native_run(request,reply,diagnostic,timeout_s=2)
                    else:
                        with self.assertRaisesRegex((ValueError, RuntimeError), expected):
                            session.await_native_run(request,reply,diagnostic,timeout_s=2)
                    provider.assert_called_once_with('a'*64,'f'*64)
            finally:
                for fd in (request,feed,read,reply,diagnostic,log):
                    if fd>=0: os.close(fd)

    def test_mac_attach_session_forwards_fresh_exact_receipt_queries(self):
        import os
        from unittest.mock import patch
        import launcher_policy_relay as relay

        digest='f'*64
        with patch.object(relay,'mac_system_policy_provider',
                          return_value=(b'fixture',b'12345678')) as provider:
            session=relay.MacStandingAttachSession(digest)
            for challenge,seen,error in (
                ('a'*64,'e'*64,True),('a'*64,digest,False),
                ('a'*64,digest,True),('b'*64,digest,False),
                ('c'*64,digest,False),('d'*64,digest,False),
            ):
                request,send=os.pipe()
                read,reply=os.pipe()
                try:
                    os.write(send,relay.frame(dict(schema='C11_POLICY_PROBE_V1',
                                                  challenge=challenge,receipt_sha256=seen)))
                    if error:
                        with self.assertRaisesRegex(PermissionError,'C11_HOST_POLICY_ATTACH_BINDING'):
                            session.forward(request,reply)
                        os.set_blocking(read,False)
                        with self.assertRaises(BlockingIOError):os.read(read,1)
                    else:
                        session.forward(request,reply)
                        self.assertEqual(json.loads(os.read(read,8448))['status'],b'fixture'.hex())
                finally:
                    for fd in (request,send,read,reply):os.close(fd)
            self.assertEqual([x.args for x in provider.call_args_list],
                             [(mark*64,digest) for mark in 'abcd'])

    def test_non_root_peer_is_rejected_before_sending_request(self):
        from launcher_policy_relay import _query_system_provider
        import socket
        a,b=socket.socketpair()
        with a,b:
            b.setblocking(False)
            with self.assertRaisesRegex(PermissionError,'C11_HOST_POLICY_PEER_NOT_SYSTEM'):
                _query_system_provider(a,'1'*64,'2'*64,lambda _: (501,20))
            with self.assertRaises(BlockingIOError):
                b.recv(1)

    def test_exact_system_peer_can_answer_and_extra_fields_are_rejected(self):
        from launcher_policy_relay import _query_system_provider, frame
        import socket
        for extra in ({},{'trust_pin':'not-allowed'}):
            a,b=socket.socketpair()
            with a,b:
                b.sendall(frame(dict(schema='C11_POLICY_REPLY_V1',status='aa',signature='bb'*8,**extra)))
                if extra:
                    with self.assertRaisesRegex(ValueError,'C11_HOST_SYSTEM_PROVIDER_RESPONSE_INVALID'):
                        _query_system_provider(a,'1'*64,'2'*64,lambda _: (0,0))
                else:
                    self.assertEqual(_query_system_provider(a,'1'*64,'2'*64,lambda _: (0,0)),(b'\xaa',b'\xbb'*8))
                    self.assertEqual(json.loads(b.recv(256))['receipt_sha256'],'2'*64)
    def test_receiver_requires_allowed_peer_and_verified_receipt(self):
        from launcher_policy_relay import serve_policy_connection, frame
        import socket
        expected = 'b' * 64
        for uid, digest, suffix, error in (
            (503, expected, b'', 'PEER_DENIED'),
            (501, 'c' * 64, b'', 'RECEIPT_DENIED'),
            (501, expected, b'\n', 'PROBE_FORMAT'),
        ):
            a, b = socket.socketpair()
            issued = []
            with a, b:
                b.sendall(frame(dict(schema='C11_POLICY_PROBE_V1', challenge='a' * 64,
                                     receipt_sha256=digest)) + suffix)
                with self.assertRaisesRegex((ValueError, PermissionError), error):
                    serve_policy_connection(a, allowed_uid=501, verified_receipt=lambda x: x == expected,
                                            issue=lambda *x: issued.append(x), peer_ids=lambda _: (uid, 20))
                self.assertEqual(issued, [])

    def test_listener_dispatches_one_locally_verified_authority_request(self):
        import os
        import socket
        import sys
        import tempfile
        from pathlib import Path
        from launcher_policy_relay import _darwin_peer_ids, serve_policy_listener_once, frame
        uid = os.getuid() or 501
        peer = _darwin_peer_ids if sys.platform == 'darwin' and os.getuid() else lambda _: (uid, 20)
        approved = 'a' * 64
        with tempfile.TemporaryDirectory() as directory:
            address = str(Path(directory).resolve() / 'p.sock')
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
                listener.bind(address)
                listener.listen(2)
                for digest in ('b' * 64, approved):
                    issued = []
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                        client.connect(address)
                        client.settimeout(1)
                        client.sendall(frame(dict(schema='C11_POLICY_PROBE_V1',
                            challenge='c' * 64, receipt_sha256=digest)))
                        def issue(challenge, receipt):
                            issued.append((challenge, receipt))
                            return b'mock policy', b'12345678'
                        args = dict(expected_address=address, allowed_uid=uid,
                                    verified_receipt=lambda x: x == approved,
                                    issue=issue, peer_ids=peer)
                        if digest == approved:
                            serve_policy_listener_once(listener, **args)
                            self.assertEqual(issued, [('c' * 64, approved)])
                            self.assertEqual(json.loads(client.recv(1024))['status'], b'mock policy'.hex())
                        else:
                            with self.assertRaisesRegex(PermissionError, 'RECEIPT_DENIED'):
                                serve_policy_listener_once(listener, **args)
                            self.assertEqual(issued, [])
                with self.assertRaisesRegex(PermissionError, 'LISTENER_MISMATCH'):
                    serve_policy_listener_once(listener, **dict(args, expected_address=address+'2'))

    def test_policy_responder_checks_exact_receipt_and_refuses_after_revocation(self):
        from launcher_policy_relay import bind_verified_policy_responder, frame
        policy = dict(schema='PAPER_LAUNCH_POLICY_V1', state='active', policy_revision=5,
                      ledger_digest='b'*64, scope_digest='c'*64)
        binding = {k: policy[k] for k in ('policy_revision', 'ledger_digest', 'scope_digest')}
        binding['policy_digest'] = sha256(frame(policy)).hexdigest()
        receipt = frame({'issued_ms':100, 'expires_ms':250})
        digest = sha256(receipt).hexdigest()
        now = 110
        signed = []
        def sign(data):
            signed.append(json.loads(data))
            return b's' * 64
        def verify(raw, sig, pin, expected, when):
            return (raw == receipt and sig == b'1'*64 and pin == b'k'*32
                    and expected == binding and 100 <= when < 250)
        respond = bind_verified_policy_responder(receipt, b'1'*64, expected=binding,
            release_key=b'k'*32, read_policy=lambda: policy.copy(), verify_ticket=verify,
            sign_policy=sign, now_ms=lambda: now)
        with self.assertRaisesRegex(PermissionError, 'BINDING_DENIED'):
            respond('a'*64, 'd'*64)
        status, signature = respond('a'*64, digest)
        self.assertEqual(signature,b's'*64)
        self.assertEqual(json.loads(status)['receipt_sha256'], digest)
        self.assertEqual(json.loads(status)['expires_ms'], 250)
        policy['state'] = 'revoked'
        with self.assertRaisesRegex(PermissionError, 'BINDING_DENIED'):
            respond('b'*64, digest)
        policy['state'] = 'active'
        now = 250
        with self.assertRaisesRegex(PermissionError, 'BINDING_DENIED'):
            respond('b'*64, digest)
        self.assertEqual(len(signed), 1)

    def test_policy_responder_does_not_deliver_witness_if_revoked_while_signing(self):
        from launcher_policy_relay import bind_verified_policy_responder, frame
        policy = dict(schema='PAPER_LAUNCH_POLICY_V1', state='active', policy_revision=5,
                      ledger_digest='b'*64, scope_digest='c'*64)
        binding = {k: policy[k] for k in ('policy_revision', 'ledger_digest', 'scope_digest')}
        binding['policy_digest'] = sha256(frame(policy)).hexdigest()
        receipt = frame({'issued_ms':100, 'expires_ms':250})

        def sign(_status):
            policy['state'] = 'revoked'
            return b's' * 64

        respond = bind_verified_policy_responder(receipt, b'1'*64, expected=binding,
            release_key=b'k'*32, read_policy=lambda: policy.copy(),
            verify_ticket=lambda *args: True, sign_policy=sign, now_ms=lambda: 110)
        with self.assertRaisesRegex(PermissionError, 'BINDING_DENIED'):
            respond('a'*64, sha256(receipt).hexdigest())

    def test_staged_release_reads_protected_ticket_without_accepting_trust_pin(self):
        import os
        import tempfile
        from pathlib import Path
        from launcher_policy_relay import _read_protected_staged_release, frame

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                f = root / 'release.json'
                packet = dict(schema='C11_MAC_STAGED_RELEASE_V1', ticket=b'fixture'.hex(),
                              signature=(b'1' * 64).hex(), expected={'policy_revision': 3})
                f.write_bytes(frame(packet))
                f.chmod(0o644)
                def read():
                    return _read_protected_staged_release(fd, ('release.json',), os.getuid())
                self.assertEqual(read(), (b'fixture', b'1'*64, {'policy_revision':3}))
                f.write_bytes(frame(dict(packet, release_key='a'*64)))
                with self.assertRaisesRegex(ValueError, 'STAGED_RELEASE_INVALID'):
                    read()
                f.write_bytes(frame(packet))
                f.chmod(0o666)
                with self.assertRaisesRegex(PermissionError, 'STORAGE_UNTRUSTED'):
                    read()
            finally:
                os.close(fd)

    def test_standing_policy_source_rejects_mutable_or_substituted_files(self):
        from launcher_policy_relay import _read_protected_policy, frame
        import os
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                scope = 'c' * 64
                grant = dict(schema='PAPER_LAUNCH_POLICY_V1', state='active',
                             policy_revision=1, ledger_digest='b' * 64, scope_digest=scope)
                (root / 'paper.json').write_bytes(frame(grant))
                (root / 'paper.json').chmod(0o644)
                # Test fixture uses its actual filesystem owner, not production root.
                read = lambda leaf='paper.json': _read_protected_policy(fd, (leaf,), os.getuid())
                self.assertEqual(read(), grant)
                (root / 'link.json').symlink_to('paper.json')
                with self.assertRaises(OSError):
                    read('link.json')
                (root / 'paper.json').chmod(0o664)
                with self.assertRaisesRegex(PermissionError, 'POLICY_STORAGE_UNTRUSTED'):
                    read()
                (root / 'paper.json').chmod(0o644)
                (root / 'paper.json').write_bytes(frame(dict(grant, candidate_image='sha256:' + 'd' * 64)))
                with self.assertRaisesRegex(ValueError, 'POLICY_STORAGE_INVALID'):
                    read()
                (root / 'paper.json').write_bytes(frame(dict(grant, state='revoked')))
                self.assertEqual(read()['state'], 'revoked')
            finally:
                os.close(fd)

    def test_policy_binds_only_verified_release_and_rechecks_at_issuance(self):
        from launcher_policy_relay import fresh_paper_policy_issuer, frame
        original = dict(schema='PAPER_LAUNCH_POLICY_V1', state='active',
                        policy_revision=2, ledger_digest='b' * 64, scope_digest='c' * 64)
        state = dict(original)
        issued = []
        approved = ('d' * 64, 'e' * 64)
        expected = {k: original[k] for k in ('policy_revision', 'ledger_digest', 'scope_digest')}
        expected['policy_digest'] = sha256(frame(original)).hexdigest()
        def downstream(challenge, digest, binding):
            issued.append((challenge, digest, binding))
            return b'witness', b'12345678'
        issue = fresh_paper_policy_issuer(lambda: dict(state),
                                         lambda digest: expected if digest in approved else None,
                                         downstream)
        for index, digest in enumerate(approved, start=1):
            self.assertEqual(issue(str(index)*64,digest), (b'witness',b'12345678'))
        self.assertEqual(len(issued),2)
        with self.assertRaisesRegex(PermissionError,'POLICY_BINDING_DENIED'):
            issue('3'*64,'f'*64)
        for key,value in (('state','revoked'), ('ledger_digest','f'*64),
                          ('scope_digest','f'*64), ('policy_revision',3)):
            state = dict(original, **{key:value})
            with self.assertRaisesRegex(PermissionError,'POLICY_BINDING_DENIED'):
                issue('4'*64,approved[0])
        self.assertEqual(len(issued),2)

    def test_mac_connection_requires_real_witness_before_any_docker_attach(self):
        from hashlib import sha256
        from unittest.mock import patch
        import launcher_policy_relay as relay
        data=b'sealed release from independent staging'
        digest=sha256(data).hexdigest()
        ticket_signature=b'ticket signature'
        release_key=b'a'*32
        policy_key=b'b'*32
        expected=dict(policy_revision=2)
        checked=[]
        def check_release(candidate,signature,pin,bindings,now):
            return (candidate,signature,pin,bindings,now)==(data,ticket_signature,release_key,expected,42)
        def verify_witness(candidate,signature,pin,bindings,challenge,status,proof,policy,now):
            checked.append(challenge)
            return (candidate,signature,pin,bindings,status,proof,policy,now)==(
                    data,ticket_signature,release_key,expected,b'attested status',b'valid signature',policy_key,42)
        with patch.object(relay,'mac_system_policy_provider',return_value=(b'attested status',b'valid signature')) as mac:
            result=relay.connect_mac_policy(data,ticket_signature,expected=expected,release_key=release_key,
                policy_key=policy_key,verify_ticket=check_release,verify_witness=verify_witness,clock=lambda:42)
            self.assertEqual(result,('C11_MAC_POLICY_CONNECTED_NOT_STARTED',digest))
            self.assertEqual(mac.call_args.args,(checked[0],digest))
            mac.reset_mock()
            with self.assertRaises(PermissionError):
                relay.connect_mac_policy(data,b'wrong signature',expected=expected,release_key=release_key,
                    policy_key=policy_key,verify_ticket=check_release,verify_witness=verify_witness,clock=lambda:42)
            mac.assert_not_called()
            mac.return_value=(b'attested status',b'wrong signature')
            with self.assertRaises(PermissionError):
                relay.connect_mac_policy(data,ticket_signature,expected=expected,release_key=release_key,
                    policy_key=policy_key,verify_ticket=check_release,verify_witness=verify_witness,clock=lambda:42)
            mac.side_effect=FileNotFoundError()
            with self.assertRaisesRegex(PermissionError,'C11_MAC_POLICY_ENDPOINT_UNAVAILABLE'):
                relay.connect_mac_policy(data,ticket_signature,expected=expected,release_key=release_key,
                    policy_key=policy_key,verify_ticket=check_release,verify_witness=verify_witness,clock=lambda:42)

    def test_mac_helper_package_denies_shell_override_unsigned_and_wrong_binary(self):
        import plistlib
        from launcher_policy_relay import check_mac_helper_package, expected_mac_policy_service_spec
        helper = b'isolated helper fixture'
        pinned = sha256(helper).hexdigest()
        spec = expected_mac_policy_service_spec()
        payload = plistlib.dumps(spec)
        def check(data=payload, binary=helper, identity=True):
            return check_mac_helper_package(data, binary, expected_sha256=pinned,
                                            verified_code_identity=identity)
        self.assertEqual(check(), 'PACKAGE_VERIFIED_NOT_ENROLLED')
        for bad in (
            dict(spec, ProgramArguments=['/bin/sh']),
            dict(spec, EnvironmentVariables={'PYTHONPATH':'/tmp'}),
            dict(spec, BundleProgram='../other'),
            dict(spec, RunAtLoad=1),
            dict(spec, Sockets={}),
            dict(spec, Sockets={'PaperPolicy': {'SockServiceName': '12345'}}),
            dict(spec, Label='org.pokadot.not-the-policy'),
        ):
            with self.assertRaisesRegex(ValueError, 'POLICY_PACKAGE_SPEC_DENIED'):
                check(plistlib.dumps(bad))
        for invalid in (b'<plist><dict>', payload.replace(b'<dict>', b'<dict><key>RunAtLoad</key><false/>', 1)):
            with self.assertRaisesRegex(ValueError, 'POLICY_PACKAGE_SPEC_DENIED'):
                check(invalid)
        with self.assertRaisesRegex(PermissionError, 'POLICY_PACKAGE_IDENTITY_DENIED'):
            check(binary=helper+b'changed')
        with self.assertRaisesRegex(PermissionError, 'POLICY_PACKAGE_IDENTITY_DENIED'):
            check(identity=False)

    def test_mac_bundle_preflight_rejects_symlink_and_mutation(self):
        import os
        import plistlib
        import tempfile
        from pathlib import Path
        from launcher_policy_relay import _preflight_mac_helper_bundle, expected_mac_policy_service_spec

        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp).resolve() / 'PaperRelease.app'
            helper = app / 'Contents/MacOS/paper-release-policy'
            spec = app / 'Contents/Library/LaunchDaemons/org.pokadot.paper-release.plist'
            helper.parent.mkdir(parents=True)
            spec.parent.mkdir(parents=True)
            helper.write_bytes(b'fixture executable')
            helper.chmod(0o755)
            spec.write_bytes(plistlib.dumps(expected_mac_policy_service_spec()))
            digest = sha256(helper.read_bytes()).hexdigest()
            verifier = helper.with_name('verify-pinned-signature')
            verifier.write_bytes(b'fixture native verifier')
            verifier.chmod(0o755)
            payload = app / 'Contents/Resources/paper-policy.pyz'
            payload.parent.mkdir()
            payload.write_bytes(b'pinned logic')
            def check(identity):
                return _preflight_mac_helper_bundle(str(app), expected_sha256=digest,
                    expected_verifier_sha256=sha256(verifier.read_bytes()).hexdigest(),
                    expected_signer_sha256=sha256(b'pinned native signer').hexdigest(),
                    expected_payload_sha256=sha256(b'pinned logic').hexdigest(),
                    verify_bundle=identity)
            signer = helper.with_name('sign-current-policy')
            signer.write_bytes(b'wrong signer')
            signer.chmod(0o755)
            with self.assertRaises(PermissionError):
                check(lambda _: True)
            signer.write_bytes(b'pinned native signer')
            self.assertEqual(check(lambda path: path == str(app)), 'PACKAGE_VERIFIED_NOT_ENROLLED')
            def exchange_payload(_):
                payload.write_bytes(b'changed runtime logic')
                return True
            with self.assertRaises(PermissionError):
                check(exchange_payload)
            with self.assertRaises(PermissionError):
                check(lambda _: True)
            payload.write_bytes(b'pinned logic')
            signer.unlink()
            signer.symlink_to('/bin/sh')
            with self.assertRaises((OSError, PermissionError)):
                check(lambda _: True)
            signer.unlink()
            signer.write_bytes(b'pinned native signer')
            signer.chmod(0o755)
            def mutate(_):
                helper.write_bytes(b'other executable')
                return True
            with self.assertRaises(PermissionError):
                check(mutate)
            helper.unlink()
            helper.symlink_to('/bin/sh')
            with self.assertRaises((OSError, PermissionError)):
                check(lambda _: True)

    def test_mac_bundle_requires_exact_native_verifier_as_an_independent_component(self):
        import plistlib
        import tempfile
        from pathlib import Path
        from launcher_policy_relay import _preflight_mac_helper_bundle, expected_mac_policy_service_spec

        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp).resolve() / 'PaperRelease.app'
            helper = app / 'Contents/MacOS/paper-release-policy'
            verifier = helper.with_name('verify-pinned-signature')
            spec = app / 'Contents/Library/LaunchDaemons/org.pokadot.paper-release.plist'
            helper.parent.mkdir(parents=True)
            spec.parent.mkdir(parents=True)
            helper.write_bytes(b'fixture executable')
            helper.chmod(0o755)
            spec.write_bytes(plistlib.dumps(expected_mac_policy_service_spec()))
            digest = sha256(helper.read_bytes()).hexdigest()
            verifier_digest = sha256(b'fixture native verifier').hexdigest()

            signer = helper.with_name('sign-current-policy')
            signer.write_bytes(b'signer')
            signer.chmod(0o755)
            payload = app / 'Contents/Resources/paper-policy.pyz'
            payload.parent.mkdir()
            payload.write_bytes(b'logic')

            def check(identity=lambda _: True):
                return _preflight_mac_helper_bundle(str(app), expected_sha256=digest,
                    expected_verifier_sha256=verifier_digest,
                    expected_signer_sha256=sha256(b'signer').hexdigest(),
                    expected_payload_sha256=sha256(b'logic').hexdigest(), verify_bundle=identity)

            with self.assertRaises((OSError, PermissionError)):
                check()
            verifier.write_bytes(b'wrong native verifier')
            verifier.chmod(0o755)
            with self.assertRaises(PermissionError):
                check()
            verifier.write_bytes(b'fixture native verifier')
            self.assertEqual(check(), 'PACKAGE_VERIFIED_NOT_ENROLLED')

            def mutate(_):
                verifier.write_bytes(b'substituted native verifier')
                return True

            with self.assertRaises(PermissionError):
                check(mutate)
            verifier.unlink()
            verifier.symlink_to('/bin/sh')
            with self.assertRaises((OSError, PermissionError)):
                check()

    def test_darwin_code_requirement_has_independent_publisher_and_no_overrides(self):
        from launcher_policy_relay import _mac_helper_requirement
        self.assertEqual(_mac_helper_requirement('org.pokadot.paper-release','9X3456789Q'),
                         'identifier "org.pokadot.paper-release" and anchor apple generic'
                         ' and certificate 1[field.1.2.840.113635.100.6.2.6] exists'
                         ' and certificate leaf[subject.OU] = "9X3456789Q"'
                         ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists')
        for ident, team in (('org.x" or true','9X3456789Q'),
                            ('org.x','-'), ('org.x',''), ('org.x',None)):
            with self.assertRaisesRegex(ValueError,'MAC_HELPER_TRUST_PIN_INVALID'):
                _mac_helper_requirement(ident,team)

    def test_host_prepare_binds_verified_ticket_to_revocable_policy_and_stable_trust(self):
        from launcher_policy_relay import prepare_standing_bootstrap, frame
        active=dict(schema='PAPER_LAUNCH_POLICY_V1',state='active',
                    policy_revision=4,ledger_digest='b'*64,scope_digest='c'*64)
        policy=dict(active)
        pins=dict(release_key=b'a'*32,policy_key=b'b'*32)
        def expected(runtime):
            return dict(policy_revision=4,ledger_digest='b'*64,scope_digest='c'*64,
                        policy_digest=sha256(frame(active)).hexdigest(),candidate_runtime=runtime)
        def prepare(ticket, proof, signature=b'0'*64, reader=lambda: dict(policy)):
            return prepare_standing_bootstrap(ticket,signature,expected=proof,read_policy=reader,
                verify_ticket=lambda raw,sig,key,known: raw==frame(known) and sig==b'0'*64 and key==pins['release_key'],
                history_quarantine=('TEST_ONLY',),**pins)
        a,b=expected('d'*64),expected('e'*64)
        x,y=prepare(frame(a),a),prepare(frame(b),b)
        self.assertEqual(x[0],y[0])
        self.assertNotEqual(x[1],y[1])
        self.assertEqual(json.loads(x[1])['history_quarantine'],['TEST_ONLY'])
        for args in ((frame(a),b),(frame(a),a,b'1'*64)):
            with self.assertRaisesRegex(PermissionError,'BOOTSTRAP_PREPARE_REFUSED'):
                prepare(*args)
        policy['state']='revoked'
        with self.assertRaisesRegex(PermissionError,'BOOTSTRAP_PREPARE_REFUSED'):
            prepare(frame(a),a)

    def test_standing_stage_cannot_mix_legacy_or_change_enrolled_scope(self):
        from pin_postmerge_parent import bind_standing_stage
        fixture=json.dumps(dict(schema='C11_STANDING_ENTRY_TRUST_V1',ledger_digest='a'*64,
                                scope_digest='b'*64,release_public_key='c'*64,policy_public_key='d'*64),
                           sort_keys=True,separators=(',',':')).encode()
        pin=sha256(fixture).hexdigest()
        stage=f'RUNTIME_SHA={"a"*64!r}\nCATALOG_SHA={"b"*64!r}\nAUTH_SHA=None\n'
        new=bind_standing_stage(stage,fixture,enrolled_digest=pin)
        self.assertIn('STANDING_ENTRY_REQUIRED=True',new)
        self.assertIn(f'STANDING_TRUST_SHA={pin!r}',new)
        self.assertIn('AUTH_SHA=None',new)
        for stage_in,trust_in,pin_in in ((stage,fixture+b'changed',pin),
                                         (stage.replace('None',repr('f'*64)),fixture,pin),
                                         (new,fixture,pin)):
            with self.assertRaisesRegex(ValueError,'C11_STANDING_STAGE_UNVERIFIED'):
                bind_standing_stage(stage_in,trust_in,enrolled_digest=pin_in)

    def test_standing_overlay_seals_public_data_without_command_or_mount_override(self):
        from pin_postmerge_parent import standing_overlay_files
        fixture=json.dumps(dict(schema='C11_STANDING_ENTRY_TRUST_V1',ledger_digest='a'*64,
                                scope_digest='b'*64,release_public_key='c'*64,policy_public_key='d'*64),
                           sort_keys=True,separators=(',',':')).encode()
        base='sha256:'+'1'*64
        pins=f'RUNTIME_SHA={"a"*64!r}\nCATALOG_SHA={"b"*64!r}\nAUTH_SHA=None\n'.encode()
        options=dict(enrolled_digest=sha256(fixture).hexdigest(),
                     verified_local_alias='c11-reviewed-overlay:'+'1'*12+'-'+'2'*16)
        items=standing_overlay_files(base,base,pins,fixture,**options)
        self.assertEqual(set(items),{'Dockerfile','stage_pin.py','standing_public_trust.json'})
        self.assertEqual(items['standing_public_trust.json'],fixture)
        self.assertIn(b'COPY --chown=0:0 --chmod=0444 standing_public_trust.json ',items['Dockerfile'])
        self.assertNotIn(b'ENTRYPOINT',items['Dockerfile'])
        self.assertNotIn(b'RUN ',items['Dockerfile'])
        with self.assertRaisesRegex(ValueError,'C11_STANDING_STAGE_IMAGE_UNVERIFIED'):
            standing_overlay_files('sha256:'+'0'*64,base,pins,fixture,**options)
        with self.assertRaisesRegex(ValueError,'C11_STANDING_STAGE_IMAGE_UNVERIFIED'):
            standing_overlay_files(base,base,pins,fixture,**dict(options,verified_local_alias='other:latest'))
