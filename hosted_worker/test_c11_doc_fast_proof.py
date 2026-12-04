import unittest
from c11_doc_fast_proof import REQ,REPO,verify_baseline,parse_checkout_sha,required_from_branch

M='a'*40
H='b'*40
S='c'*40
T='d'*40
def evidence():
    return dict(base=M,branch=dict(protected=True,commit=dict(sha=M)),
                pr=dict(merged=True,merge_commit_sha=M,head=dict(sha=H,repo=dict(full_name=REPO)),
                        base=dict(ref='main',repo=dict(full_name=REPO))),
                run=dict(event='pull_request',head_sha=H,status='completed',conclusion='success',
                        path='.github/workflows/c11-ci.yml',repository=dict(full_name=REPO),
                        head_repository=dict(full_name=REPO)),
                jobs=[dict(name=n,status='completed',conclusion='success') for n in REQ],
                required=list(REQ),main_tree=T, tested_tree=T)

class Receipt(unittest.TestCase):
    def test_verified_base(self):
        self.assertTrue(verify_baseline(**evidence()))
    def test_unmerged_draft_skipped_foreign_or_tree_difference_cannot_pass(self):
        p=evidence()
        for patch in (dict(branch=dict(p['branch'],protected=False)),
                      dict(pr=dict(p['pr'],merged=False)),
                      dict(run=dict(p['run'],repository=dict(full_name='fork/repo'))),
                      dict(jobs=p['jobs'][:1]),dict(tested_tree='e'*40),
                      dict(jobs=[dict(p['jobs'][0],conclusion='skipped'),p['jobs'][1]])):
            with self.subTest(patch=patch),self.assertRaises(ValueError):
                verify_baseline(**(p|patch))
    def test_checkout_evidence_is_strict(self):
        prefix='2026-12-04T01:02:03.1000000Z '
        a=prefix+'[command]/usr/bin/git log -1 --format=%H\n'+prefix+S+'\n'
        self.assertEqual(parse_checkout_sha(a),S)
        for bad in (a+a,'no exact checkout',a.replace(S,'bogus')):
            with self.assertRaises(ValueError): parse_checkout_sha(bad)

    def test_readable_branch_policy_must_name_github_actions_and_both_checks(self):
        src=dict(protected=True,protection=dict(enabled=True,
                   required_status_checks=dict(checks=[dict(app_id=15368,context=n) for n in REQ],
                   contexts=list(REQ),enforcement_level='everyone')))
        self.assertEqual(required_from_branch(src),list(REQ))
        src['protection']['required_status_checks']['checks'][0]['app_id']=1
        with self.assertRaisesRegex(ValueError,'REQUIRED_POLICY_NOT_VERIFIABLE'):
            required_from_branch(src)
        with self.assertRaisesRegex(ValueError,'REQUIRED_POLICY_NOT_VERIFIABLE'):
            required_from_branch(dict(protected=True))
