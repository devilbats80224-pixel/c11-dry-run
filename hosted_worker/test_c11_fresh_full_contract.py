"""Synthetic proof-gate tests, never execution or authorization evidence."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import c11_fresh_full_contract as m

BASE=m.A1_DIAGNOSTIC_BASE
EXACT='9a3f6f4a9f6f733f3d965ad220fbf0f732abd104'


class FreshFullContract(unittest.TestCase):
    def binding(self):
        return m.BuildBinding('a'*40,'b'*40,BASE,1001,2,'sha256:'+'c'*64,'d'*64,'e'*64)

    def sample(self):
        logs={m.OCT_CASE:m.OCT_MARKER+"{'NOT_DUE': 3024, 'NO_SIGNAL': 1503} 1503"}
        for part,case in enumerate(m.PARTS):
            a={'partition':part,'partitions':8,'expected_keys':9,'expected_due':3,
               'counts':{'NOT_DUE':6,'actual_callbacks':3},'trace_sha256':'d'*64}
            b={'partition':part,'keys':9,'rows':18,'trace_sha256':'e'*64}
            logs[case]='\n'.join((m.PRIMARY_MARKER+json.dumps(a),m.MODELED_MARKER+json.dumps(b)))
        return logs,[m.run_receipt(log,case,self.binding()) for case,log in logs.items()]

    def test_fixed_sealed_three_asset_set_never_fetches_unsafe_or_wrong_bytes(self):
        name=next(iter(m.INPUT_PINS))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            root=Path(tmp).resolve(); p=root/name
            with self.assertRaises(FileNotFoundError):m.verified_frozen_input(root,name)
            p.write_bytes(b'local fixture')
            with self.assertRaisesRegex(ValueError,'DIGEST_MISMATCH'):m.verified_frozen_input(root,name)
            with patch.dict(m.INPUT_PINS,{name:sha256(b'local fixture').hexdigest()}):
                self.assertEqual(m.verified_frozen_input(root,name),p)
                copied=root/'exclusive-copy'
                self.assertEqual(m.verified_frozen_input(root,name,copied),copied)
                self.assertEqual(copied.read_bytes(),b'local fixture')
                with self.assertRaises(FileExistsError):m.verified_frozen_input(root,name,copied)
                self.assertEqual(copied.read_bytes(),b'local fixture')
                p.write_bytes(b'wrong input')
                with self.assertRaisesRegex(ValueError,'DIGEST_MISMATCH'):
                    m.verified_frozen_input(root,name,root/'bad-copy')
                self.assertFalse((root/'bad-copy').exists())
                p.write_bytes(b'local fixture')
                alias=root/'alias';p.rename(alias);p.symlink_to(alias)
                with self.assertRaises(OSError):m.verified_frozen_input(root,name)
            with self.assertRaisesRegex(ValueError,'UNKNOWN_FIXTURE'):m.verified_frozen_input(root,'../other')

    def test_actual_fresh_full_fetch_hook_never_falls_back_to_network(self):
        import os
        import fetch_release_fixture as fetch
        name=next(iter(m.INPUT_PINS))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            root=Path(tmp).resolve()
            origin=root/'source'; origin.mkdir(mode=0o700)
            p=origin/name; target=root/'exclusive-output'
            with patch.dict(os.environ,{'C11_FRESH_FULL_PRESEED':str(origin)}), patch.object(fetch,'run') as http:
                self.assertEqual(fetch.fetch(fetch.ROOT+name,m.INPUT_PINS[name],target),1)
                self.assertFalse(target.exists())
                p.write_bytes(b'same pinned bytes')
                with patch.dict(m.INPUT_PINS,{name:sha256(b'same pinned bytes').hexdigest()}):
                    self.assertEqual(fetch.fetch(fetch.ROOT+name,'0'*64,target),1)
                    self.assertEqual(fetch.fetch(fetch.ROOT+name,m.INPUT_PINS[name],target),0)
                    self.assertEqual(target.read_bytes(),b'same pinned bytes')
                http.assert_not_called()

    def test_exact_build_and_authentic_marker_inventory_no_partial_or_cross_run(self):
        logs,rows=self.sample();binding=self.binding()
        self.assertRegex(m.verify_complete(binding,logs,rows),m.SHA64)
        for bad in (rows[:-1],rows[:-1]+[rows[0]],
                    [rows[0] | {'build': rows[0]['build'] | {'attempt':1}}]+rows[1:],
                    [rows[0] | {'build': rows[0]['build'] | {'image':'sha256:'+'f'*64}}]+rows[1:],
                    [rows[0] | {'build': rows[0]['build'] | {'run':1002}}]+rows[1:],
                    [rows[0] | {'build': rows[0]['build'] | {'tree':'f'*40}}]+rows[1:],
                    [rows[0] | {'october':rows[0]['october']|{'rows':100}}]+rows[1:]):
            with self.assertRaises(ValueError):m.verify_complete(binding,logs,bad)
        for case in (m.OCT_CASE,m.PARTS[0]):
            with self.assertRaises(ValueError):m.verify_complete(binding,logs|{case:''},rows)
            with self.assertRaises(ValueError):m.verify_complete(binding,logs|{case:logs[case]+'\n'+logs[case]},rows)
        case=m.PARTS[0]; swaped=logs[m.PARTS[1]]
        with self.assertRaisesRegex(ValueError,'PARTITION'):m.verify_complete(binding,logs|{case:swaped},rows)

    def test_same_attempt_authentic_actions_jobs_and_timestamped_markers(self):
        import c11_fresh_full_actions as a
        b=self.binding(); binding=b.checked(); head='8'*40
        traces,_=self.sample()
        stamp='2026-12-01T00:00:00.1234567Z '
        wrap=lambda lines: '\n'.join(stamp+x for x in ('[command]/usr/bin/git log -1 --format=%H',b.merge,*lines))
        payload={a.BUILD:wrap([a.BUILDER+json.dumps({k:binding[k] for k in ('merge','tree','image','launch_manifest')})]),
                 a.SEED_JOB:wrap([a.SEED+json.dumps({'merge':b.merge,'run':b.run,'attempt':b.attempt,'pins':m.INPUT_PINS})])}
        payload.update({f'C11 replay ({case})':wrap([a.MATRIX+json.dumps({'case':case,'build':binding}),*trace.splitlines()])
                        for case,trace in traces.items()})
        jobs=[{'id':i,'name':name,'run_id':b.run,'run_attempt':b.attempt,'status':'completed',
               'conclusion':'success','head_sha':head} for i,name in enumerate(payload,1)]
        data={f'actions/runs/{b.run}/attempts/{b.attempt}':
                {'id':b.run,'run_attempt':b.attempt,'event':'pull_request','path':a.WORKFLOW,
                 'repository':{'full_name':a.REPO},'head_repository':{'full_name':a.REPO},
                 'head_sha':head,'status':'in_progress','conclusion':None},
              f'git/commits/{b.merge}':{'sha':b.merge,'tree':{'sha':b.tree},'parents':[{'sha':b.base},{'sha':head}]},
              f'actions/runs/{b.run}/attempts/{b.attempt}/jobs?per_page=100':
                 {'jobs':jobs,'total_count':len(jobs)}}
        read=lambda j:payload[jobs[j-1]['name']]
        self.assertRegex(a.verify_actions(binding=b,head=head,api=data.__getitem__,read=read)['digest'],m.SHA64)
        target=jobs[-1]
        for k,v in (('run_attempt',1),('status','queued'),('conclusion','cancelled'),('head_sha',b.merge)):
            with patch.dict(target,{k:v}):
                with self.assertRaisesRegex(ValueError,'REQUIRED_JOB_NOT_PROVED'):
                    a.verify_actions(binding=b,head=head,api=data.__getitem__,read=read)
        with patch.dict(payload,{target['name']:payload[target['name']].replace(stamp+m.MODELED_MARKER,m.MODELED_MARKER)}):
            with self.assertRaisesRegex(ValueError,'MARKER_NOT_UNIQUE'):
                a.verify_actions(binding=b,head=head,api=data.__getitem__,read=read)
        with patch.dict(payload,{a.BUILD:payload[a.BUILD].replace(b.image,'sha256:'+'f'*64)}):
            with self.assertRaisesRegex(ValueError,'BUILDER_OUTPUT_MISMATCH'):
                a.verify_actions(binding=b,head=head,api=data.__getitem__,read=read)

    def test_only_proof_rollup_uses_its_separate_manifest_input(self):
        import os
        import c11_fresh_full_actions as a
        b=self.binding(); head='8'*40
        env={'GITHUB_RUN_ID':str(b.run),'GITHUB_RUN_ATTEMPT':str(b.attempt),
             'C11_BUILDER_IMAGE':b.image,'C11_FRESH_FULL_GRAPH':b.graph}
        with patch.object(a,'identity',return_value=(b.merge,b.base,head,b.tree)), patch.dict(os.environ,env,clear=True):
            with patch.dict(os.environ,{'C11_LAUNCH_SNAPSHOT':f'{b.merge}:{b.launch_manifest}'}):
                self.assertEqual(a.staged_binding('C11_LAUNCH_SNAPSHOT'),(b,head))
                with self.assertRaises(KeyError):
                    a.staged_binding('C11_FRESH_FULL_PROOF_SNAPSHOT')
            with patch.dict(os.environ,{'C11_FRESH_FULL_PROOF_SNAPSHOT':f'{b.merge}:{b.launch_manifest}'}):
                self.assertEqual(a.staged_binding('C11_FRESH_FULL_PROOF_SNAPSHOT'),(b,head))
                with self.assertRaises(KeyError):
                    a.staged_binding('C11_LAUNCH_SNAPSHOT')

    def test_actual_shallow_git_merge_requires_two_layers(self):
        import os
        import c11_fresh_full_actions as a
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
            root=Path(tmp).resolve(); upstream=root/'upstream'
            env=os.environ|{'GIT_AUTHOR_NAME':'fixture','GIT_AUTHOR_EMAIL':'fixture@example.invalid',
                            'GIT_COMMITTER_NAME':'fixture','GIT_COMMITTER_EMAIL':'fixture@example.invalid'}
            quiet=lambda *argv,cwd=root,input=None:subprocess.check_output(
                ['git',*argv],cwd=cwd,input=input,env=env,stderr=subprocess.DEVNULL).decode().strip()
            quiet('init','-q',str(upstream))
            tree=quiet('mktree',cwd=upstream,input=b'')
            base=quiet('commit-tree',tree,'-m','base',cwd=upstream)
            head=quiet('commit-tree',tree,'-m','head',cwd=upstream)
            merge=quiet('commit-tree',tree,'-p',base,'-p',head,'-m','merge',cwd=upstream)
            quiet('update-ref','refs/heads/candidate',merge,cwd=upstream)
            for depth in (1,2):
                dst=root/f'depth-{depth}'
                quiet('clone','-q','-b','candidate','--depth',str(depth),upstream.as_uri(),str(dst))
                def git(exe,*args):
                    assert exe=='git'
                    return quiet(*args,cwd=dst).encode()
                with patch.object(a,'run',side_effect=git),patch.dict(os.environ,{'GITHUB_SHA':merge}):
                    if depth==1:
                        with self.assertRaisesRegex(ValueError,'DEPTH_OR_PARENT_SCOPE'):
                            a.identity()
                    else:
                        self.assertEqual(a.identity(),(merge,base,head,tree))

    def test_existing_workflow_keeps_real_archive_paths_intact(self):
        flow=(Path(__file__).resolve().parent.parent/'.github/workflows/c11-ci.yml').read_text()
        self.assertIn('needs: [build-image, packaged-proof, hosted-case, verified-snapshot, archival-market-proof, frozen-history-inputs]',flow)
        self.assertIn('test "$FROZEN_RESULT" = success',flow)
        self.assertEqual(flow.count('C11_FRESH_FULL_PROOF_SNAPSHOT: ${{ needs.build-image.outputs.launch_snapshot }}'),1)
        self.assertEqual(flow.count('C11_LAUNCH_SNAPSHOT: ${{ needs.build-image.outputs.launch_snapshot }}'),3)
        self.assertIn("fetch-depth: ${{ needs.archival-market-proof.outputs.archive_mode == 'fresh-full' && 2 || 1 }}",flow)
        seed=flow.split('  frozen-history-inputs:\n')[1].split('  packaged-proof:\n')[0]
        self.assertIn('fetch-depth: 2',seed)
        self.assertIn('unset C11_ARCHIVED_MARKET_SHA C11_FRESH_MODELED_SHA',flow)
        self.assertIn('fresh-modeled) export C11_FRESH_MODELED_SHA=',flow)
        self.assertIn('hosted_worker/c11_formal_reuse.py gate "$GITHUB_SHA"',flow)

    def test_exact_real_lexical_graph_and_changed_scope_are_distinct_from_reuse(self):
        lineage=subprocess.check_output(['git','rev-list','--first-parent','HEAD'],text=True).splitlines()
        self.assertIn(BASE,lineage)
        # PR branch tests the reviewed source commit; after squash the first
        # protected successor has the exact same protected leaf/fixture graph.
        exact=lineage[lineage.index(BASE)-1]
        self.assertRegex(m.approved_a1_graph(BASE,exact),m.SHA64)
        with self.assertRaisesRegex(ValueError,'PROTECTED_BASE'):
            m.approved_a1_graph('a'*40,exact)
        with self.assertRaisesRegex(ValueError,'LEAF_SET'):
            m.approved_a1_graph(BASE,BASE)
        with patch.dict(m.A1_DIAGNOSTIC_SCOPE,{next(iter(m.A1_DIAGNOSTIC_SCOPE)):('1'*64,'2'*64)}):
            with self.assertRaisesRegex(ValueError,'LEAF_DIGEST'):
                m.approved_a1_graph(BASE,exact)
        from c11_archival_reuse import select_archive_mode
        subsequent=list(reversed(lineage[:lineage.index(BASE)]))
        with_hook=[s for s in subsequent if b'C11_FRESH_FULL_PRESEED' in subprocess.check_output(
            ['git','show',s+':hosted_worker/fetch_release_fixture.py'])]
        self.assertTrue(with_hook, 'the reviewed first fresh-full workflow must be present')
        tested=with_hook[0]
        self.assertEqual(select_archive_mode(BASE,tested),('fresh-full',m.approved_a1_graph(BASE,tested)))
        with patch.dict(m.A1_DIAGNOSTIC_SCOPE,{next(iter(m.A1_DIAGNOSTIC_SCOPE)):('1'*64,'2'*64)}):
            with self.assertRaisesRegex(ValueError,'LEAF_DIGEST'):
                select_archive_mode(BASE,tested)


    def test_native_entry_detail_exact_scope_runs_fresh_full_only(self):
        import c11_archival_reuse as archive
        base=m.NATIVE_ENTRY_DIAGNOSTIC_BASE
        lineage=subprocess.check_output(['git','rev-list','--first-parent','HEAD'],text=True).splitlines()
        self.assertIn(base,lineage)
        # Current tested merge tree is preferred; a later protected child
        # may instead bind the previously reviewed exact source successor.
        exact=None
        for candidate in lineage[:lineage.index(base)]:
            try:
                graph=m.approved_native_entry_diagnostic_graph(base,candidate)
            except ValueError:
                continue
            exact=candidate
            break
        self.assertIsNotNone(exact,'exact reviewed six-file diagnostic, mandatory version record and fresh-full contract must exist')
        self.assertRegex(graph,m.SHA64)
        self.assertEqual(archive.select_archive_mode(base,exact),('fresh-full',graph))
        with self.assertRaisesRegex(ValueError,'PROTECTED_BASE'):
            m.approved_native_entry_diagnostic_graph('a'*40,exact)
        with self.assertRaisesRegex(ValueError,'CHANGED_PATHS'):
            m.approved_native_entry_diagnostic_graph(base,base)
        leaf=next(iter(m.NATIVE_ENTRY_DIAGNOSTIC_SCOPE))
        with patch.dict(m.NATIVE_ENTRY_DIAGNOSTIC_SCOPE,{leaf:('1'*64,'2'*64)}):
            with self.assertRaisesRegex(ValueError,'LEAF_DIGEST'):
                archive.select_archive_mode(base,exact)
        original=archive.run
        def adjacent(*args):
            data=original(*args)
            if args[:4]==('git','diff','--name-only','-z') and args[4:]==(base,exact):
                return data+b'hosted_worker/source/c11_worker/runtime_facts.py\0'
            return data
        with patch.object(archive,'run',side_effect=adjacent):
            with self.assertRaisesRegex(ValueError,'CHANGED_PATHS'):
                m.approved_native_entry_diagnostic_graph(base,exact)
        def changed_leaf(*args):
            data=original(*args)
            if args==('git','show',exact+':'+leaf):
                return data+b'\n# altered diagnostic leaf\n'
            return data
        with patch.object(archive,'run',side_effect=changed_leaf):
            with self.assertRaisesRegex(ValueError,'LEAF_DIGEST'):
                m.approved_native_entry_diagnostic_graph(base,exact)
        def changed_record(*args):
            data=original(*args)
            if args==('git','show',exact+':'+m.NATIVE_ENTRY_DIAGNOSTIC_VERSION_RECORD):
                return data+b'\n# altered version record\n'
            return data
        with patch.object(archive,'run',side_effect=changed_record):
            with self.assertRaisesRegex(ValueError,'VERSION_RECORD'):
                m.approved_native_entry_diagnostic_graph(base,exact)
        def adjacent_record(*args):
            data=original(*args)
            if args[:4]==('git','diff','--name-only','-z') and args[4:]==(base,exact):
                return data+b'docs/version-records/unreviewed.md\0'
            return data
        with patch.object(archive,'run',side_effect=adjacent_record):
            with self.assertRaisesRegex(ValueError,'CHANGED_PATHS'):
                m.approved_native_entry_diagnostic_graph(base,exact)


    def test_incumbent_detail_exact_new_scope_requires_fresh_full(self):
        import c11_archival_reuse as archive
        base=m.INCUMBENT_DETAIL_BASE
        lineage=subprocess.check_output(['git','rev-list','--first-parent','HEAD'],text=True).splitlines()
        self.assertIn(base,lineage);exact=None
        for candidate in lineage[:lineage.index(base)]:
            try:graph=m.approved_incumbent_detail_graph(base,candidate)
            except ValueError:continue
            exact=candidate;break
        self.assertIsNotNone(exact,'current independent reviewed diagnostic and exact mandatory runner must be in lineage')
        self.assertEqual(archive.select_archive_mode(base,exact),('fresh-full',graph))
        with self.assertRaisesRegex(ValueError,'PROTECTED_BASE'):
            m.approved_incumbent_detail_graph('a'*40,exact)
        with self.assertRaisesRegex(ValueError,'CHANGED_PATHS'):
            m.approved_incumbent_detail_graph(base,base)
        original=archive.run
        for path in m.INCUMBENT_DETAIL_SCOPE:
            def changed(*args):
                data=original(*args)
                if args==('git','show',exact+':'+path):return data+b'\n# unreviewed change\n'
                return data
            with self.subTest(path=path),patch.object(archive,'run',side_effect=changed):
                with self.assertRaisesRegex(ValueError,'LEAF_DIGEST'):
                    m.approved_incumbent_detail_graph(base,exact)
        def adjacent(*args):
            data=original(*args)
            if args==('git','diff','--name-only','-z',base,exact):return data+b'hosted_worker/source/c11_worker/native_worker.py\0'
            return data
        with patch.object(archive,'run',side_effect=adjacent):
            with self.assertRaisesRegex(ValueError,'CHANGED_PATHS'):
                m.approved_incumbent_detail_graph(base,exact)

if __name__ == '__main__':
    unittest.main()
