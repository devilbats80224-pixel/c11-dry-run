import unittest
from pathlib import Path

from c11_archival_reuse import MARKERS, checked_october, checked_rows


class ArchiveEvidence(unittest.TestCase):
    def test_require_both_unique_and_same_partition(self):
        log=''.join(f'2026-12-05T00:00:00Z {name} {{"partition": 3}}\n' for name in MARKERS)
        checked_rows(log,3)
        for bad in (log+log,log.splitlines()[0],log.replace('"partition": 3','"partition": 2')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                checked_rows(bad,3)

    def test_runtime_fault_diagnostics_identity_and_archive_closure(self):
        from unittest.mock import patch
        import c11_archival_reuse as mod
        base = 'c6169b499e0b9070a37975e675ff4cc3e2a5d634'
        exact = mod.VOLUME_REPLAY_BASE  # Fixed, independently protected startup-only control.
        path = 'hosted_worker/source/c11_worker/startup_status.py'
        before, after = (mod.run('git','show',rev+':'+path) for rev in (base,exact))
        self.assertTrue(mod.runtime_fault_diagnostics_transition(path,before,after))
        self.assertFalse(mod.runtime_fault_diagnostics_transition(path,before+b'# drift',after))
        self.assertFalse(mod.runtime_fault_diagnostics_transition(path,before,after+b'# drift'))
        self.assertFalse(mod.runtime_fault_diagnostics_transition('other.py',before,after))
        for ancestor in (base,mod.FRESH_ANCHOR):
            mod.verify_scope(ancestor,exact)
        with patch.object(mod,'describe',return_value={'changed_direct_or_transitive_sources':[path]}):
            with self.assertRaisesRegex(ValueError,'ARCHIVE_REACHABLE_MODULE_CHANGED'):
                mod.verify_scope(base,exact)

    def test_exact_expanded_runtime_labels_preserve_only_unreachable_archive_scope(self):
        from unittest.mock import patch
        import c11_archival_reuse as mod
        base = '2032cad335555dc955279ac8c7a43f3cfe6e78ec'
        exact = 'da5e8138740eb24fbaebb7d61a0471deec751d49'
        path = 'hosted_worker/source/c11_worker/startup_status.py'
        before,after = (mod.run('git','show',rev+':'+path) for rev in (base,exact))
        # Bind only this exact reviewed classifier successor. Future unrelated
        # source changes use their own original verified scope, never this test.
        if mod.sha256(after).hexdigest() != 'def37a5fe6dd95bc069bdde31010dee9c7e78e634ff28cd20d01158e57ea6e62':
            self.skipTest('Current candidate is not the exact diagnostic successor')
        self.assertTrue(mod.runtime_fault_diagnostics_transition(path,before,after))
        self.assertFalse(mod.runtime_fault_diagnostics_transition(path,before+b'# drift',after))
        self.assertFalse(mod.runtime_fault_diagnostics_transition(path,before,after+b'# drift'))
        self.assertFalse(mod.runtime_fault_diagnostics_transition('other.py',before,after))
        self.assertFalse(mod.runtime_fault_diagnostics_transition(path,after,before))
        # Actual committed candidate against exact protected base: all archived
        # fixture/recipe/entrypoint sources must still be independently equal.
        mod.verify_scope(base,exact)
        self.assertEqual(mod.archive_replay_mode(base,exact),'reuse')
        describe=mod.describe
        def reachable(old,new,target):
            result=describe(old,new,target)
            return dict(result,changed_direct_or_transitive_sources=[path])
        with patch.object(mod,'describe',side_effect=reachable):
            with self.assertRaisesRegex(ValueError,'ARCHIVE_REACHABLE_MODULE_CHANGED'):
                mod.verify_scope(base,exact)

    def test_incident_validation_is_exact_new_unreachable_leaf(self):
        from unittest.mock import patch
        import c11_archival_reuse as mod
        base='2032cad335555dc955279ac8c7a43f3cfe6e78ec'
        exact='3d09a5a5158602686db5d210e42278aa0211f613'
        path=mod.INCIDENT_VALIDATION_PATH
        if not mod.run('git','ls-tree',exact,'--',path):
            self.skipTest('Incident validation is not yet present')
        show=lambda rev,name:mod.run('git','show',rev+':'+name)
        self.assertTrue(mod.incident_validation_new_leaf(base,exact,path,show))
        self.assertFalse(mod.incident_validation_new_leaf(exact,exact,path,show))
        self.assertFalse(mod.incident_validation_new_leaf(base,exact,'other.py',show))
        self.assertFalse(mod.incident_validation_new_leaf(base,exact,path,lambda *_:b'altered'))
        from types import SimpleNamespace
        refs=sorted(mod.INCIDENT_VALIDATION_REFERENCES|{'hosted_worker/source/c11_worker/native_worker.py'})
        out=''.join(exact+':'+p+'\n' for p in refs).encode()
        payload=show(exact,path)
        with patch.object(mod.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=out)):
            with patch.object(mod,'run',return_value=b''):
                self.assertFalse(mod.incident_validation_new_leaf(base,exact,path,show=lambda *_:payload))
        mod.verify_scope(base,exact)

    def test_exact_stopped_outage_startup_historical_closure(self):
        from unittest.mock import patch
        import c11_archival_reuse as mod
        exact='20178a79325006617e4838dcef984cf90d996c93'
        if mod.run('git','merge-base',exact,'HEAD').decode().strip()!=exact:
            self.skipTest('Stopped outage proposal is not in current history')
        show=lambda rev,path:mod.run('git','show',rev+':'+path)
        for base in mod.STOPPED_OUTAGE_REVIEW_BASES:
            changed=mod.run('git','diff','--name-only',base,exact,'--','hosted_worker/source').decode().splitlines()
            self.assertTrue(mod.stopped_outage_startup_transition(base,exact,changed,show))
            self.assertFalse(mod.stopped_outage_startup_transition(base,exact,changed[:-1],show))
            for target in mod.STOPPED_OUTAGE_STARTUP_SCOPE:
                drift=lambda rev,path:show(rev,path)+(b'\n# unexpected source' if rev==exact and path==target else b'')
                self.assertFalse(mod.stopped_outage_startup_transition(base,exact,changed,drift))
            mod.verify_scope(base,exact)
            self.assertEqual(mod.archive_replay_mode(base,exact),'reuse')
            describe=mod.describe
            def reachable(old,new,target):
                result=describe(old,new,target)
                return dict(result,changed_direct_or_transitive_sources=[mod.INCIDENT_VALIDATION_PATH])
            with patch.object(mod,'describe',side_effect=reachable):
                with self.assertRaisesRegex(ValueError,'ARCHIVE_REACHABLE_MODULE_CHANGED'):
                    mod.verify_scope(base,exact)
        self.assertFalse(mod.stopped_outage_startup_transition('f'*40,exact,list(mod.STOPPED_OUTAGE_STARTUP_SCOPE),show))

    def test_changed_modeled_route_requires_fresh_evidence(self):
        from unittest.mock import patch
        import c11_archival_reuse as mod

        candidate = mod.run('git','rev-parse','HEAD').decode().strip()
        base = mod.VOLUME_REPLAY_BASE
        anchor = mod.OPERATIONAL_PREDECESSOR_BASE
        if mod.run('git','merge-base',anchor,candidate).decode().strip() == anchor:
            # The #296 scope is exactly the protected patch, not a descendant
            # that happens to retain the same final volume-path hashes.
            exact = anchor
        else:
            exact = candidate
            if exact == base or not all(
                mod.sha256(mod.run('git','show',exact+':'+path)).hexdigest()==hashes[1]
                for path,hashes in mod.VOLUME_REPLAY_SCOPE.items()
            ):
                self.skipTest('Current candidate is not the exact reviewed volume patch')
        with self.assertRaisesRegex(ValueError,'ARCHIVE_RUNTIME_SCOPE_CHANGED'):
            mod.verify_scope(base,exact)
        self.assertEqual(mod.archive_replay_mode(base,exact),'fresh-modeled')
        describe=mod.describe
        def drift(old,new,target):
            result=describe(old,new,target)
            if target=='nov_sixteen_day_native_primary':
                result['changed_direct_or_transitive_sources']=['unreviewed.py']
            return result
        with patch.object(mod,'describe',side_effect=drift):
            with self.assertRaisesRegex(ValueError,'ARCHIVE_REACHABLE_MODULE_CHANGED'):
                mod.archive_replay_mode(base,exact)

    def test_operational_predecessor_only_reuses_unchanged_archived_closures(self):
        from unittest.mock import patch
        import c11_archival_reuse as mod

        base = mod.OPERATIONAL_PREDECESSOR_BASE
        exact = mod.run('git','rev-parse','HEAD').decode().strip()
        changed = mod.run('git','diff','--name-only','-z',base,exact,'--',
                          'hosted_worker/source','native_ccxt_projection',
                          'native_history_scheduler').decode().split('\x00')[:-1]
        allowed = mod.OPERATIONAL_PREDECESSOR_SCOPE
        if set(changed) != set(allowed):
            self.skipTest('Current candidate is not the exact reviewed operational predecessor delta')
        show = lambda rev,path: mod.run('git','show',rev+':'+path)
        self.assertTrue(mod.operational_predecessor_transition(base,exact,changed,show))
        self.assertFalse(mod.operational_predecessor_transition(base,exact,
            changed+['hosted_worker/source/unreviewed.py'],show))
        for target in changed:
            def drift(rev,path):
                return show(rev,path)+(b'# drift' if rev==exact and path==target else b'')
            with self.subTest(target=target):
                self.assertFalse(mod.operational_predecessor_transition(base,exact,changed,drift))

        self.assertEqual(mod.archive_replay_mode(base,exact),'reuse')
        with self.assertRaisesRegex(ValueError,'ARCHIVE_FRESH_MODELED_SCOPE_MISMATCH'):
            mod.archive_replay_mode(mod.VOLUME_REPLAY_BASE,exact)

        describe = mod.describe
        def graph_drift(old,new,target):
            proof = describe(old,new,target)
            if target == 'nov_modeled_nw5_sweep':
                return dict(proof,changed_direct_or_transitive_sources=[changed[0]])
            return proof
        with patch.object(mod,'describe',side_effect=graph_drift):
            with self.assertRaisesRegex(ValueError,'ARCHIVE_REACHABLE_MODULE_CHANGED'):
                mod.verify_scope(base,exact)

        def unresolved_drift(old,new,target):
            proof = describe(old,new,target)
            if target == 'nov_modeled_nw5_sweep':
                return dict(proof,unresolved=proof['unresolved']+['ambiguous:not-a-pinned-source'])
            return proof
        with patch.object(mod,'describe',side_effect=unresolved_drift):
            with self.assertRaisesRegex(ValueError,'ARCHIVE_MODULE_RESOLUTION_CHANGED'):
                mod.verify_scope(base,exact)

    def test_protected_modeled_promotion_requires_exact_attempt_checkout_and_image(self):
        import json
        from unittest.mock import patch
        import c11_archival_reuse as mod
        from c11_fresh_modeled_receipt import LOG_RECEIPT, OI, SOURCE
        base, anchor, tested = ('a'*40, 'b'*40, 'c'*40)
        image = 'sha256:'+'d'*64
        stamp = '2026-01-01T00:00:00Z '
        jobs = [dict(id=i, name=n, status='completed', conclusion='success')
                for i,n in enumerate([mod.BUILD,*(f'C11 replay ({n})' for n in mod.PARTS)],1)]
        verified = dict(tested_source=tested, baseline_run=99, baseline_attempt=3)
        pr = dict(merged=True, merge_commit_sha=anchor,
                  base=dict(ref='main',repo=dict(full_name=mod.REPO)),
                  head=dict(repo=dict(full_name=mod.REPO)))

        def develop(*, change=None):
            def gh(path):
                if path=='pulls/296':
                    return pr
                assert path=='actions/runs/99/attempts/3/jobs?per_page=100'
                return dict(total_count=len(jobs),jobs=jobs)
            def run(*args):
                if args[0]=='git':
                    assert args==('git','rev-parse',anchor+'^1')
                    return (('e'*40 if change=='parent' else mod.VOLUME_REPLAY_BASE)+'\n').encode()
                id_=int(args[-1].split('/')[-2])
                checkout=('e'*40 if change=='checkout' and id_==2 else tested)
                if id_==1:
                    line='C11_EXACT_REPLAY_IMAGE '+image+' '+'0'*64
                else:
                    row=dict(exact=tested,partition=id_-2,trace_sha256='f'*64,
                             image=image,attempt=3,source_pin=SOURCE,oi_pin=OI)
                    if id_==2 and change=='attempt':
                        row['attempt']=2
                    if id_==2 and change=='image':
                        row['image']='sha256:'+'e'*64
                    line=LOG_RECEIPT+json.dumps(row)
                    if id_==2 and change=='missing':
                        line='no receipt'
                return (stamp+checkout+'\n'+stamp+line+'\n').encode()

            with patch.object(mod,'gh',side_effect=gh), patch.object(mod,'run',side_effect=run), \
                    patch.object(mod,'verify_scope') as guard, \
                    patch.object(mod,'review_remote_base',return_value=verified) as review, \
                    patch.object(mod,'parse_checkout_sha',side_effect=lambda s:s.splitlines()[0].split()[1]):
                out=mod.review_protected_volume_modeled_anchor(base)
                self.assertEqual(guard.call_count,2)
                review.assert_called_once_with(anchor,protected_tip=base)
                return out

        self.assertEqual(len(develop()['modeled']),8)
        for change,error in (
            ('parent','FIRST_PARENT'), ('checkout','WRONG_CHECKOUT'),
            ('attempt','WRONG_OR_DUPLICATE_RECEIPT'), ('image','WRONG_OR_DUPLICATE_RECEIPT'),
            ('missing','JOB_RECEIPT_MISSING'),
        ):
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,error):
                develop(change=change)

    def test_october_actual_callback_count(self):
        good="2026-12-05T00:00:00Z C11_OCT_DAY_ZERO_INDEPENDENT_TRACE_COUNTS {'NOT_DUE': 3024} 700\n"
        checked_october(good)
        for bad in (good+good,good.replace('700','0'),good.replace('700','1504')):
            with self.assertRaises(ValueError):
                checked_october(bad)

    def test_startup_only_exception_requires_exact_before_and_after_bytes(self):
        from hashlib import sha256
        from unittest.mock import patch
        import c11_archival_reuse as mod
        f='hosted_worker/source/c11_worker/startup_status.py'
        H=lambda x:sha256(x).hexdigest()
        with patch.dict(mod.DOCKER_PAPER_STARTUP_ONLY,{f:(H(b'old'),H(b'new'))},clear=True):
            self.assertTrue(mod.startup_only_transition(f,b'old',b'new'))
            self.assertFalse(mod.startup_only_transition(f,b'Old',b'new'))
            self.assertFalse(mod.startup_only_transition(f,b'old',b'New'))
            self.assertFalse(mod.startup_only_transition('different.py',b'old',b'new'))

    def test_held_gap_acquisition_history_receipt_requires_exact_module(self):
        import subprocess
        import c11_archival_reuse as mod
        path = 'hosted_worker/source/c11_worker/paper_holding_continuity.py'
        old = subprocess.check_output(['git','show',f'81fb951615279106a31e345244fbfd8d779a0090:{path}'])
        new = subprocess.check_output(['git','show',f'e335b705a9ccf26f91a04c52ddb007f106e7fe26:{path}'])
        for artifact in (old,new):
            self.assertTrue(mod.paper_holding_module_verified(path,artifact))
            self.assertFalse(mod.paper_holding_module_verified(path,artifact+b'# changed'))
            self.assertFalse(mod.paper_holding_module_verified('another.py',artifact))
        mod.verify_scope(mod.FRESH_ANCHOR,'e335b705a9ccf26f91a04c52ddb007f106e7fe26')

    def test_fresh_paper_verifier_leaves_protected_market_graph_unchanged(self):
        import subprocess
        from unittest.mock import patch
        import c11_archival_reuse as mod
        base = 'f9f05efec18f051c00bf6fc15625e4e2373b5a9a'
        head = 'c6169b499e0b9070a37975e675ff4cc3e2a5d634'  # frozen reviewed positive fixture
        mod.verify_scope(base, head)
        mod.verify_scope(mod.FRESH_ANCHOR, head)
        current_protected = '9d1f85c9917a70f2fc2b54dadff6d56537d71952'
        mod.verify_scope(current_protected, head)
        original = mod.run
        def tamper(*args):
            out = original(*args)
            if args == ('git', 'show', head+':hosted_worker/source/c11_worker/fresh_epoch_readonly.py'):
                return out+b'# drift'
            return out
        with patch.object(mod,'run',tamper):
            with self.assertRaisesRegex(ValueError,'ARCHIVE_RUNTIME_SCOPE_CHANGED'):
                mod.verify_scope(current_protected, head)
            with self.assertRaisesRegex(ValueError,'ARCHIVE_RUNTIME_SCOPE_CHANGED'):
                mod.verify_scope(base,head)
        original_describe=mod.describe
        def reached(old,new,target):
            return original_describe(old,new,target)|{'changed_direct_or_transitive_sources':['fresh_epoch_readonly.py']}
        with patch.object(mod,'describe',reached):
            with self.assertRaisesRegex(ValueError,'ARCHIVE_REACHABLE_MODULE_CHANGED'):
                mod.verify_scope(base,head)

    def test_public_relay_allows_only_exact_pairs_never_archive_reachability(self):
        import subprocess
        from unittest.mock import patch
        import c11_archival_reuse as mod
        base = '42b4496d62a900b8890a98d1e3a5336adb9da7df'
        head = 'c6169b499e0b9070a37975e675ff4cc3e2a5d634'  # frozen reviewed positive fixture
        original=mod.run
        changes=original('git','diff','--name-only',base,head,'--','hosted_worker/source').decode().splitlines()
        paths=sorted(set(changes)&mod.PAPER_PUBLIC_RELAY_ONLY.keys())
        # Walk every admitted file for the first relay rollout; later scopes
        # with no changed relay files still exercise the hashed predicate below.
        for path in paths:
            before=original('git','show',base+':'+path)
            after=original('git','show',head+':'+path)
            self.assertTrue(mod.paper_public_relay_transition(path,before,after))
            self.assertFalse(mod.paper_public_relay_transition(path,before+b'# drift',after))
            self.assertFalse(mod.paper_public_relay_transition(path,before,after+b'# drift'))
            self.assertFalse(mod.paper_public_relay_transition('other.py',before,after))
        if paths:
            path=paths[0]
            def tamper(*args):
                out=original(*args)
                return out+b'# relay drift' if args==('git','show',head+':'+path) else out
            with patch.object(mod,'run',tamper):
                with self.assertRaisesRegex(ValueError,'ARCHIVE_RUNTIME_SCOPE_CHANGED'):
                    mod.verify_scope(base,head)
            real_describe=mod.describe
            def now_reached(old,new,target):
                return real_describe(old,new,target)|{'changed_direct_or_transitive_sources':[path]}
            with patch.object(mod,'describe',now_reached):
                with self.assertRaisesRegex(ValueError,'ARCHIVE_REACHABLE_MODULE_CHANGED'):
                    mod.verify_scope(base,head)

    def test_fresh_epoch_shared_startup_review_accepts_only_pinned_transitions(self):
        import subprocess
        import c11_archival_reuse as mod
        candidate='a16873289b5782d9a757401f5a6b6fbea43dd254'
        for path in ('hosted_worker/source/c11/paper_runtime.py',
                     'hosted_worker/source/c11_worker/v4_entry.py'):
            read=lambda ref: subprocess.check_output(['git','show',ref+':'+path])
            before,after=read(mod.FRESH_ANCHOR),read(candidate)
            self.assertTrue(mod.startup_only_transition(path,before,after))
            for old,new in ((before+b'# drift',after),(before,after+b'# drift'),(after,before)):
                self.assertFalse(mod.startup_only_transition(path,old,new))

    def test_paper_late_reuse_is_not_a_path_allowlist(self):
        from hashlib import sha256
        from unittest.mock import patch
        import c11_archival_reuse as mod
        name=next(iter(mod.PAPER_LATE_ONLY))
        H=lambda x:sha256(x).hexdigest()
        with patch.dict(mod.PAPER_LATE_ONLY,{name:(H(b'old'),H(b'new'))},clear=True):
            self.assertTrue(mod.late_only_transition(name,b'old',b'new'))
            self.assertFalse(mod.late_only_transition(name,b'old',b'new-and-edit'))
            self.assertFalse(mod.late_only_transition(name,b'old-and-edit',b'new'))
            self.assertFalse(mod.late_only_transition('different.py',b'old',b'new'))

    def test_paper_followup_preserves_prior_review_and_exact_candidate_hops(self):
        import subprocess
        import c11_archival_reuse as mod

        previous = 'a3f7cc9a838aaf1bf589ae8f39ab72b1717e1a2f'
        for module in ('owner_wrapper', 'warm_release_binding'):
            name = f'hosted_worker/source/c11_owned_modules/{module}.py'
            content = lambda ref: subprocess.check_output(['git', 'show', f'{ref}:{name}'])
            anchor, reviewed = content(mod.FRESH_ANCHOR), content(previous)
            # Current review pins remain independently valid after future edits.
            followup = Path(name).read_bytes()
            with self.subTest(module=module):
                # Exercise historical hops against immutable historical contents.
                # The later behavioral change has a separate exact test below.
                if module=='warm_release_binding':
                    followup=content('f61469cb9361f94dab5e83c62f0c980c794855b1')
                    self.assertTrue(mod.late_only_transition(name,anchor,followup))
                    self.assertFalse(mod.late_only_transition(name,anchor,followup+b'# edited'))
                    continue
                for source, target in ((anchor, reviewed), (reviewed, followup), (anchor, followup)):
                    self.assertTrue(mod.late_only_transition(name, source, target))
                    self.assertFalse(mod.late_only_transition(name, source, target+b'# edited'))
                self.assertFalse(mod.late_only_transition(name, followup, reviewed))

    def test_late_renewal_requires_exact_old_and_new_bytes(self):
        import subprocess
        import c11_archival_reuse as mod
        previous='f61469cb9361f94dab5e83c62f0c980c794855b1'
        for path in mod.PAPER_LATE_RENEWAL_ONLY:
            current=subprocess.check_output(['git','show',f'62dd6c173d312009308767f9b7dc3c6d1804f741:{path}'])
            for ref in (mod.FRESH_ANCHOR,previous):
                before=subprocess.check_output(['git','show',f'{ref}:{path}'])
                with self.subTest(path=path,base=ref):
                    self.assertTrue(mod.late_renewal_transition(path,before,current))
                    self.assertFalse(mod.late_renewal_transition(path,before+b'# edit',current))
                    self.assertFalse(mod.late_renewal_transition(path,before,current+b'# edit'))
                    self.assertFalse(mod.late_renewal_transition('other.py',before,current))

    def test_precallback_rebind_does_not_relax_historical_reuse(self):
        import subprocess
        import c11_archival_reuse as mod
        previous='62dd6c173d312009308767f9b7dc3c6d1804f741'
        for path in mod.PAPER_PRECALLBACK_REBIND_ONLY:
            current=subprocess.check_output(['git','show',
                f'c2e5de4022c6ff462b3c5057cbfc59db0ac4123e:{path}'])
            for ref in (mod.FRESH_ANCHOR,previous):
                before=subprocess.check_output(['git','show',f'{ref}:{path}'])
                with self.subTest(path=path,base=ref):
                    self.assertTrue(mod.precallback_rebind_transition(path,before,current))
                    self.assertFalse(mod.precallback_rebind_transition(path,before+b'# edit',current))
                    self.assertFalse(mod.precallback_rebind_transition(path,before,current+b'# edit'))
                    self.assertFalse(mod.precallback_rebind_transition('other.py',before,current))

    def test_retained_prefix_is_bound_to_exact_paper_only_source(self):
        import subprocess
        import c11_archival_reuse as mod
        path=next(iter(mod.PAPER_RETAINED_MINUTE_PREFIX_ONLY))
        current=subprocess.check_output(['git','show',f'82cf1180ccda6e0f3d097c6f63f8be9bf3414804:{path}'])
        for ref in (mod.FRESH_ANCHOR,'c2e5de4022c6ff462b3c5057cbfc59db0ac4123e'):
            before=subprocess.check_output(['git','show',f'{ref}:{path}'])
            self.assertTrue(mod.retained_minute_prefix_transition(path,before,current))
            self.assertFalse(mod.retained_minute_prefix_transition(path,before+b'# edit',current))
            self.assertFalse(mod.retained_minute_prefix_transition(path,before,current+b'# edit'))
            self.assertFalse(mod.retained_minute_prefix_transition('other.py',before,current))

    def test_terminal_five_projection_accepts_only_verified_paper_scope(self):
        import subprocess
        import c11_archival_reuse as mod
        path=next(iter(mod.PAPER_TERMINAL_FIVE_PROJECTION_ONLY))
        current=subprocess.check_output(['git','show',
            f'bc43755881cbafa7188aa45a9ccbc31604bb25a5:{path}'])
        for ref in (mod.FRESH_ANCHOR,'82cf1180ccda6e0f3d097c6f63f8be9bf3414804'):
            before=subprocess.check_output(['git','show',f'{ref}:{path}'])
            self.assertTrue(mod.terminal_five_projection_transition(path,before,current))
            self.assertFalse(mod.terminal_five_projection_transition(path,before+b'# edit',current))
            self.assertFalse(mod.terminal_five_projection_transition(path,before,current+b'# edit'))
            self.assertFalse(mod.terminal_five_projection_transition('other.py',before,current))

    def test_exact_late_anchor_preserves_protected_transitive_history(self):
        import subprocess
        import c11_archival_reuse as mod
        path='hosted_worker/source/c11_owned_modules/warm_release_binding.py'
        release='669cfa6aa79cc59073bf00dac0bb1f1a52fab40e'
        blob=lambda rev: subprocess.check_output(['git','show',f'{rev}:{path}'])
        current=blob(release)
        for ref in (mod.FRESH_ANCHOR,'c0c35b9d941feae16ac1a50e6bc289b0141f922a'):
            before=blob(ref)
            self.assertTrue(mod.late_exact_anchor_transition(path,before,current))
            self.assertFalse(mod.late_exact_anchor_transition(path,before+b'# edit',current))
            self.assertFalse(mod.late_exact_anchor_transition(path,before,current+b'# edit'))
            self.assertFalse(mod.late_exact_anchor_transition('other.py',before,current))
        # Neither exact source hash waives the unchanged archive import graph.
        mod.verify_scope(mod.FRESH_ANCHOR,release)

    def test_late_prior_hour_live_only_pin_rejects_any_source_drift(self):
        import subprocess
        import c11_archival_reuse as mod
        path=next(iter(mod.PAPER_LATE_PRIOR_HOUR_ONLY))
        current=Path(path).read_bytes()
        frozen=mod.PAPER_LATE_PRIOR_HOUR_ONLY[path][1]
        if mod.sha256(current).hexdigest()!=frozen:
            # Later changes must preserve immutable fixture identity rather than
            # silently extending the approved projection transition.
            current=subprocess.check_output(['git','cat-file','blob','203fd63e321037f1300ac15ed4f25728c150b5fb'])
        for ref in (mod.FRESH_ANCHOR,'0d9079805ed22c99da5f9a4a73102d2b3b1c3832'):
            before=subprocess.check_output(['git','show',f'{ref}:{path}'])
            self.assertTrue(mod.late_prior_hour_transition(path,before,current))
            self.assertFalse(mod.late_prior_hour_transition(path,before+b'# edit',current))
            self.assertFalse(mod.late_prior_hour_transition(path,before,current+b'# edit'))
            self.assertFalse(mod.late_prior_hour_transition('other.py',before,current))

    def test_unwired_requeue_requires_exact_sources_for_both_bases(self):
        import subprocess
        import c11_archival_reuse as mod
        previous='d46abe0cce3fdb0bfad2df9b1b8f7121183bf845'
        case_ref='8aadddf4415bc0904d3e3ed5e75786ee2bab1340'
        for path in mod.PAPER_UNWIRED_REQUEUE_ONLY:
            current=subprocess.check_output(['git','show',f'{case_ref}:{path}'])
            for ref in (mod.FRESH_ANCHOR,previous):
                before=subprocess.check_output(['git','show',f'{ref}:{path}'])
                with self.subTest(path=path,base=ref):
                    self.assertTrue(mod.unwired_requeue_transition(path,before,current))
                    self.assertFalse(mod.unwired_requeue_transition(path,before+b'# edit',current))
                    self.assertFalse(mod.unwired_requeue_transition(path,before,current+b'# edit'))
                    self.assertFalse(mod.unwired_requeue_transition('other.py',before,current))

    def test_exact_terminal_pre_go_telemetry_is_not_blanket_archive_permission(self):
        import subprocess
        import c11_archival_reuse as mod
        previous='5aa06c04c251fc76ed71de7e18735da829c0a187'
        case_ref='985d1c495d1b8032a6f27b907d21f00000fb3ae2'
        for path in mod.PAPER_TERMINAL_PRE_GO_TRACE_ONLY:
            current=subprocess.check_output(['git','show',f'{case_ref}:{path}'])
            for base in (mod.FRESH_ANCHOR,previous):
                before=subprocess.check_output(['git','show',f'{base}:{path}'])
                with self.subTest(path=path,base=base):
                    self.assertTrue(mod.terminal_pre_go_transition(path,before,current))
                    self.assertFalse(mod.terminal_pre_go_transition(path,before+b'# edit',current))
                    self.assertFalse(mod.terminal_pre_go_transition(path,before,current+b'# edit'))
                    self.assertFalse(mod.terminal_pre_go_transition('other.py',before,current))

    def test_original_prewire_pins_do_not_admit_unreviewed_bytes(self):
        import subprocess
        import c11_archival_reuse as mod
        previous='438f45d27636a857781ce2ea5cfad13b1de16e08'
        current=Path(__file__).resolve().parents[1]
        for path in mod.PAPER_ORIGINAL_PREWIRE_TRACE_ONLY:
            after=(current/path).read_bytes()
            for base in (mod.FRESH_ANCHOR,previous):
                before=subprocess.check_output(['git','show',f'{base}:{path}'])
                with self.subTest(path=path,base=base):
                    self.assertTrue(mod.original_prewire_transition(path,before,after))
                    self.assertFalse(mod.original_prewire_transition(path,before+b'# edit',after))
                    self.assertFalse(mod.original_prewire_transition(path,before,after+b'# edit'))
                    self.assertFalse(mod.original_prewire_transition('other.py',before,after))

    def test_reviewed_history_receipt_does_not_admit_unreviewed_bytes(self):
        import subprocess
        import c11_archival_reuse as mod
        previous='fa413ac98da78d6b784ac5be1af8aa59ca6ac98f'
        checked_tip='317cfd85904f47c35217488ed301ca1b2802f0cc'
        for path in mod.PAPER_REVIEWED_SCOPE_RECEIPT_ONLY:
            after=subprocess.check_output(['git','show',f'{checked_tip}:{path}'])
            for base in (mod.FRESH_ANCHOR,previous):
                before=subprocess.check_output(['git','show',f'{base}:{path}'])
                with self.subTest(path=path,base=base):
                    self.assertTrue(mod.reviewed_scope_receipt_transition(path,before,after))
                    self.assertFalse(mod.reviewed_scope_receipt_transition(path,before+b'# edit',after))
                    self.assertFalse(mod.reviewed_scope_receipt_transition(path,before,after+b'# edit'))
                    self.assertFalse(mod.reviewed_scope_receipt_transition('other.py',before,after))

    def test_opg_paper_repair_has_exact_bytes_and_no_reachable_archive_delta(self):
        import subprocess
        import c11_archival_reuse as mod
        current=Path(__file__).resolve().parents[1]
        tip='317cfd85904f47c35217488ed301ca1b2802f0cc'
        for base in (mod.FRESH_ANCHOR,tip):
            before_tree=mod.checkout(base)
            after_tree=mod.checkout(tip)
            for path in mod.PAPER_OPG_NATIVE_RETAINED_ONLY:
                before=subprocess.check_output(['git','show',f'{base}:{path}'])
                after=(current/path).read_bytes()
                after_tree[path]=after
                with self.subTest(path=path,base=base):
                    self.assertTrue(mod.opg_native_retained_transition(path,before,after))
                    self.assertFalse(mod.opg_native_retained_transition(path,before+b'# edit',after))
                    self.assertFalse(mod.opg_native_retained_transition(path,before,after+b'# edit'))
                    self.assertFalse(mod.opg_native_retained_transition('other.py',before,after))
            for target in mod.ENTRY:
                self.assertFalse(mod.describe(before_tree,after_tree,target)['changed_direct_or_transitive_sources'])

    def test_pr_gate_does_not_start_history_on_missing_proof(self):
        workflow=(Path(__file__).resolve().parents[1]/'.github/workflows/c11-ci.yml').read_text()
        self.assertIn("needs.archival-market-proof.result == 'success'",workflow)
        self.assertIn('test "$GITHUB_SHA" = "$C11_ARCHIVED_MARKET_SHA"',workflow)
        self.assertIn('test "$ARCHIVED_SHA" = "$GITHUB_SHA"',workflow)


class HistoricalFreshAnchor(unittest.TestCase):
    def test_latest_merged_receipt_cannot_replace_pinned_fresh_evidence(self):
        from c11_archival_reuse import FRESH_ANCHOR, FRESH_RUN, anchor_through_protected_lineage
        self.assertEqual(anchor_through_protected_lineage(FRESH_ANCHOR,{'baseline_run':FRESH_RUN}),
                         {'baseline_run':FRESH_RUN})
        with self.assertRaises(ValueError):
            anchor_through_protected_lineage(FRESH_ANCHOR,{'baseline_run':111})


    def test_many_earlier_merges_require_one_exact_scope_compare(self):
        from unittest.mock import patch
        import c11_archival_reuse as mod
        tip='b'*40
        fake_log=('\n'.join([tip]+[f'{i:040x}' for i in range(40)]+[mod.FRESH_ANCHOR])+'\n').encode()
        with patch.object(mod,'run',return_value=fake_log) as git, \
             patch.object(mod,'verify_scope') as compare, \
             patch.object(mod,'gh') as intermediate, \
             patch.object(mod,'review_fresh_history_anchor',return_value={'baseline_run':mod.FRESH_RUN},create=True):
            got=mod.anchor_through_protected_lineage(tip,{'baseline_run':55})
            self.assertEqual(got,{'baseline_run':mod.FRESH_RUN})
            git.assert_called_once_with('git','rev-list','--first-parent',tip)
            compare.assert_called_once_with(mod.FRESH_ANCHOR,tip)
            intermediate.assert_not_called()

    def test_exact_changed_history_or_missing_anchor_never_reuses(self):
        from unittest.mock import patch
        import c11_archival_reuse as mod
        tip='b'*40
        for have_anchor in (False,True):
            log=(tip+'\n'+(mod.FRESH_ANCHOR+'\n' if have_anchor else '')).encode()
            with self.subTest(have_anchor=have_anchor), \
                 patch.object(mod,'run',return_value=log), \
                 patch.object(mod,'verify_scope',side_effect=ValueError('input changed')) as compare, \
                 patch.object(mod,'review_fresh_history_anchor',create=True) as auth:
                with self.assertRaisesRegex(ValueError,'input changed' if have_anchor else 'LINEAGE'):
                    mod.anchor_through_protected_lineage(tip,{'baseline_run':55})
                self.assertEqual(compare.call_count,int(have_anchor))
                auth.assert_not_called()


if __name__=='__main__':
    unittest.main()
