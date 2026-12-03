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
