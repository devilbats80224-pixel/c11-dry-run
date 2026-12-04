import unittest
from hashlib import sha256

from c11_verified_snapshot_reuse import fingerprint, select, REPO, WORKFLOW

BLOB=b'complete exact replay trace\n'
def pin(ch):
    return ch*64

def spec(shard, **overrides):
    return dict(image='sha256:'+pin('a'),engine=pin('b'),runner=pin('c'),schema=pin('d'),
                fixture=pin('e'),roster=pin('f'),partition=pin(shard), **overrides)

def receipt(material, **overrides):
    return dict(
        dict(fingerprint=fingerprint(material), snapshot_sha256=sha256(BLOB).hexdigest(),
             source_commit='f'*40, repo=REPO,workflow=WORKFLOW,ref='refs/heads/main',
             runner='github-hosted', conclusion='success',run_id=125,attempt=1)
        | overrides)


class Cache(unittest.TestCase):
    def decision(self, section, record=None, *, verified=True, blob=BLOB):
        return select(section, {'s0': (record or receipt(spec('0')),blob)}, verify_origin=lambda _:verified)

    def test_never_reexecute_when_all_material_inputs_and_verified_bytes_match(self):
        self.assertEqual(self.decision({'s0':spec('0')}),{'s0':'REUSE_EXACT_PROOF'})

    def test_change_only_reruns_affected_slice(self):
        self.assertEqual(self.decision({'s0':dict(spec('0'),partition=pin('9')),
                                        's1':spec('1')}),
                         {'s0':'MATERIAL_INPUT_CHANGED','s1':'NO_RECEIPT'})
        for field in ('image','engine','runner','schema','fixture','roster','partition'):
            value='sha256:'+pin('9') if field=='image' else pin('9')
            self.assertEqual(self.decision({'s0':dict(spec('0'),**{field:value})})['s0'],
                             'MATERIAL_INPUT_CHANGED')

    def test_proof_not_self_certified_draft_failed_or_corrupt(self):
        section={'s0':spec('0')}
        for kwargs in ({'verified':False},{'verified':'yes'},{'blob':b'different bytes'},
                       {'record':receipt(spec('0'),ref='refs/pull/200/merge')},
                       {'record':receipt(spec('0'),runner='self-hosted')},
                       {'record':receipt(spec('0'),conclusion='skipped')},
                       {'record':receipt(spec('0'),repo='other/repo')}):
            with self.subTest(kwargs=kwargs):
                self.assertNotEqual(self.decision(section,**kwargs)['s0'],'REUSE_EXACT_PROOF')

    def test_unreviewed_scope_cannot_be_equated(self):
        self.assertEqual(self.decision({'s0':dict(spec('0'),wallet=True)})['s0'],
                         'MATERIAL_SCOPE_UNKNOWN')
