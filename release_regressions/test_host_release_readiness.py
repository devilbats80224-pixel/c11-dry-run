"""Trusted GitHub and package/tree evidence, not operator authorization."""
import unittest
from host_release_readiness import verify, ReadinessError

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
