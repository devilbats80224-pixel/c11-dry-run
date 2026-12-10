import ast
from pathlib import Path
import unittest

ENTRY=Path(__file__).resolve().parents[1]/'hosted_worker/source/c11_owned_modules/release_stage.py'

def funcs(*names):
    tree=ast.parse(ENTRY.read_bytes())
    present=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in names]
    env={}
    exec(compile(ast.Module(body=present,type_ignores=[]),str(ENTRY),'exec'),env)
    return env

class DestinationProfileTests(unittest.TestCase):
    def test_host_profile_changes_only_observation_scope(self):
        scope={'mode':'C11_PAPER_ONLY','ledger':'/c11-paper/trades.c11.paper.sqlite',
               'wallet_usdt':1000,'policy_tree_sha256':'a'*64,
               'generation_floor':22,'publication_binding':'b'*64}
        profile={'publication_mount':[1,2,1,3],'generation_floor':139}
        calls=[]
        def read(mount,floor): calls.append((mount,floor))
        f=funcs('_validated_paper_destination')['_validated_paper_destination']
        out,mount=f(profile,scope,binding_for=lambda _: 'c'*64,read_verified=read)
        self.assertEqual(calls,[((1,2,1,3),139)])
        self.assertEqual({k for k in out if out[k]!=scope[k]},{'publication_binding','generation_floor'})
        self.assertEqual(mount,(1,2,1,3))
        self.assertEqual(scope['generation_floor'],22)

    def test_no_old_source_relabel_or_strategy_overrides(self):
        scope={'mode':'C11_PAPER_ONLY','ledger':'/c11-paper/trades.c11.paper.sqlite',
               'generation_floor':22,'publication_binding':'b'*64}
        profile={'publication_mount':[1,2,1,3],'generation_floor':139}
        f=funcs('_validated_paper_destination')['_validated_paper_destination']
        for p,b in ((profile,'b'*64), (profile|{'wallet_usdt':500},'c'*64),
                    (profile|{'generation_floor':False},'c'*64),
                    (profile|{'publication_mount':[1,2,1,-3]},'c'*64)):
            with self.subTest(p=p),self.assertRaisesRegex(PermissionError,'C11_PAPER_DESTINATION_PROFILE_REFUSED'):
                f(p,scope,binding_for=lambda _: b,
                  read_verified=lambda *_: self.fail('invalid inputs must not read the feed'))

    def test_no_profile_allowed_in_baked_authorization(self):
        f=funcs('_paper_envelope_shape')['_paper_envelope_shape']
        envelope=dict(schema='C11_DOCKER_PAPER_ENVELOPE_V2',paper_record={},history_quarantine=[],
                      destination_profile={'publication_mount':[1,2,1,3],'generation_floor':139})
        self.assertTrue(f(envelope,detached=True))
        self.assertFalse(f(envelope,detached=False))
        self.assertFalse(f(envelope|{'unknown':1},detached=True))
        v1={k:v for k,v in envelope.items() if k!='destination_profile'}|{'schema':'C11_DOCKER_PAPER_ENVELOPE_V1'}
        self.assertTrue(f(v1,detached=False))
        self.assertTrue(f(v1,detached=True))
        self.assertFalse(f(v1|{'destination_profile':{}},detached=True))

    def test_host_builder_binds_profile_to_same_verified_scope_before_emission(self):
        from hashlib import sha256
        import json
        from host_release_readiness import ReadinessError
        from paper_docker_handoff import prepare_seal
        query='ef5fea69e4bea1b579e2857dcf8dcc65f7516edecad0e0310a7b3a2ff377b815'
        mount=[1,2,1,3]
        binding=sha256(json.dumps(['docker-oi20-v1',query,*mount],separators=(',',':')).encode()).hexdigest()
        scope=dict(runtime_scope=dict(publication_binding=binding,generation_floor=139),history_quarantine=['SYNTH'])
        candidate='sha256:'+'d'*64
        before=dict(state='EXACT_READONLY_RESTORE',source_db_versions_stable=True,
                    open=1,orders_open=0,unconfirmed=0,ledger_binding='a'*64,
                    held_position_fingerprint='b'*64,
                    restored_full_logical_hashes=dict.fromkeys(('trades.c11.paper.sqlite','intents.sqlite'),'c'*64))
        ci=dict(state='CHECKS_VERIFIED_NOT_AUTHORIZED',verified_local_image_id=candidate,merged='4'*40,
                attestation='GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED')
        offline=dict(state='NATIVE_OFFLINE_STARTUP_VERIFIED',scope=scope,dry_run=True,
                     candidate_runtime='1'*64,catalog_digest='2'*64,image=candidate)
        def pack(profile):
            return prepare_seal(ci,before,before,'sha256:'+'e'*64,offline,read_scope=lambda:scope,
                authorizes=lambda r:r['scope']==scope,verified_runtime='1'*64,verified_catalog='2'*64,
                now_ms=1000,destination_profile=profile)
        profile=dict(publication_mount=mount,generation_floor=139)
        self.assertEqual(json.loads(pack(profile)[1])['schema'],'C11_DOCKER_PAPER_ENVELOPE_V2')
        with self.assertRaisesRegex(ReadinessError,'C11_DOCKER_HANDOFF_DESTINATION_SCOPE_MISMATCH'):
            pack(profile|{'generation_floor':140})
