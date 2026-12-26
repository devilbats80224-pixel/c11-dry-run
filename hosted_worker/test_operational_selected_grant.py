from contextlib import nullcontext
import fcntl
from hashlib import sha256
import os
import runpy
from pathlib import Path
from types import SimpleNamespace
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from binding import Hold,canonical
import operational_selected_grant as selected
import outer_seed_lock
import one_shot
import paper_runtime


class SelectedGrant(unittest.TestCase):
    def test_stopped_outage_attestation_nonactivating(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        import stopped_outage_attestation as att
        release, owner = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        def pub(key): return key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
        def sha(raw): return sha256(raw).hexdigest()
        def h(name): return sha(name.encode())
        grant={key:h(key) for key in selected.HASH_FIELDS}
        grant.update({key:[17,i] for i,key in enumerate(selected.ID_FIELDS,1)})
        grant.update(schema=selected.SCHEMA,epoch='a'*32,role='candidate',wallet_usdt=1000,dry_run=True,
                     held_count=2,issued_ms=1000,expires_ms=60_000,publication=[2,3,4,5],generation_floor=27)
        body=canonical(grant); gsha=sha(body)
        role=canonical({k:grant[k] for k in ('epoch','role','install_sha','reservation_sha','runtime','catalog','scope_digest','state','ledger','journal','writer','control','old_image')}|{'schema':'C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1'})
        boot=canonical({k:grant[k] for k in selected.BOOT_FIELDS}|{'schema':'C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1','grant_sha':gsha})
        local=dict(pid_namespace=[4,8],net_namespace=[4,9],cgroup_namespace=[4,10],start_ticks=222)
        cg='0::/docker/'+grant['cid']+'\n'; challenge=h('fresh challenge')
        instance=canonical({k:grant[k] for k in selected.INSTANCE_BINDINGS}|local|dict(schema=selected.INSTANCE_SCHEMA,grant_sha=gsha,host=h('host'),host_pid=1201,host_cgroup=cg,daemon=[7,6],challenge=challenge,issued_ms=1200,expires_ms=8000))
        stop={k:grant[k] for k in att.IDENTITIES}|dict(cid=grant['prior_cid'],image=grant['old_image'],running=False,pid=0,restart_policy='no',writer_count=0,unconfirmed_intents=0,observed_ms=1150)
        stop_raw=canonical(stop)
        inert=local|dict(cid=grant['cid'],image=grant['image'],instance_sha=sha(instance),challenge=challenge,inert=True,state_opened=False,writer_count=0,observed_ms=1250)
        inert_raw=canonical(inert)
        evidence=dict(inert_observation_sha=sha(inert_raw),checkpoint_sha=h('checkpoint'),backup_sha=grant['backup_sha'],venue_receipt_sha=h('venue'),stopped_observation_sha=sha(stop_raw),outage_evidence_sha=h('outage'))
        args=dict(grant_raw=body,grant_signature=release.sign(selected.DOMAIN+body),role_raw=role,role_signature=release.sign(selected.ENROLLMENT_DOMAIN+role),role_policy_signature=owner.sign(selected.POLICY_ENROLLMENT_DOMAIN+role),approved_role_sha=sha(role),boot_raw=boot,boot_signature=owner.sign(selected.BOOT_DOMAIN+boot),instance_raw=instance,instance_signature=owner.sign(selected.INSTANCE_DOMAIN+instance),release_key=pub(release),policy_key=pub(owner),expected={k:grant[k] for k in ('install_sha','reservation_sha','runtime','catalog','role','scope_digest')},cgroup=cg,local=local,expected_host=h('host'),expected_daemon=[7,6],challenge=challenge,now=1500,observed_stopped_raw=stop_raw,observed_inert_raw=inert_raw,expected_evidence=evidence)
        row=evidence|dict(schema=att.SCHEMA,grant_sha=gsha,boot_sha=sha(boot),role_sha=sha(role),instance_sha=sha(instance),challenge=challenge,issued_ms=1300,expires_ms=7000)
        def verify(rec=row,overrides=None,rd=att.RELEASE_DOMAIN,od=att.OWNER_DOMAIN):
            raw=canonical(rec)
            return att.verify_stopped_outage_attestation(raw,release.sign(rd+raw),owner.sign(od+raw),**(args|(overrides or {})))
        result=verify();self.assertFalse(result['activation_authorized']);self.assertEqual(result['ledger_writes'],0);self.assertFalse(result['venue_provenance_proved'])
        for k in (*att.EVIDENCE_FIELDS,'grant_sha','boot_sha','role_sha','instance_sha','challenge'):
            with self.subTest(field=k),self.assertRaises(Hold): verify(row|{k:h('foreign')})
        for k,v in (('running',True),('pid',1),('restart_policy','always'),('writer_count',1),('unconfirmed_intents',1),('cid',grant['cid']),('image',grant['image']),('ledger',[18,99]),('observed_ms',1201)):
            bad=canonical(stop|{k:v}); e=evidence|{'stopped_observation_sha':sha(bad)}
            with self.subTest(stopped=k),self.assertRaises(Hold): verify(row|e,{'expected_evidence':e,'observed_stopped_raw':bad})
        for k,v in (('inert',False),('state_opened',True),('writer_count',1),('cid',grant['prior_cid']),('start_ticks',223),('observed_ms',1301)):
            bad=canonical(inert|{k:v}); e=evidence|{'inert_observation_sha':sha(bad)}
            with self.subTest(inert=k),self.assertRaises(Hold): verify(row|e,{'expected_evidence':e,'observed_inert_raw':bad})
        for drift in ({'now':7000},{'local':local|{'start_ticks':223}},{'expected_evidence':evidence|{'venue_receipt_sha':h('foreign')}},{'policy_key':pub(release)}):
            with self.subTest(drift=tuple(drift)),self.assertRaises(Hold): verify(overrides=drift)
        with self.assertRaises(Hold): verify(rd=selected.DOMAIN)
        with self.assertRaises(Hold): verify(od=selected.BOOT_DOMAIN)
        with self.assertRaises(Hold): verify(row|{'extra':True})

        # Actual detached signature verification at the proposed entry seam.
        # The native planner is a synthetic test double here; its existing
        # packaged native Holding test remains independent. There is no venue
        # attestor or real account in this test.
        from stopped_outage_entry_preflight import preflight_stopped_outage_entry, CHAIN_FIELDS
        import operational_outage_supplement as sup
        from bridge_protocol import Refused
        from v4_entry import run_locked
        checkpoint_bytes=b'synthetic checkpoint bytes'; observed_bytes=b'synthetic observed bytes'
        entry_evidence=evidence|{'checkpoint_sha':sha(checkpoint_bytes)}
        commitment={'schema':'C11_OUTAGE_ENTRY_EVIDENCE_COMMITMENT_V1','observed_sha':sha(observed_bytes),**{k:v for k,v in entry_evidence.items() if k!='outage_evidence_sha'}}
        entry_evidence['outage_evidence_sha']=sha(canonical(commitment))
        stopped_raw=canonical(row|entry_evidence)
        supplement_raw=canonical({k:grant[k] for k in sup.SCOPE}|dict(schema=sup.SCHEMA,grant_sha=gsha,owner_boot_sha=sha(boot),owner_instance_sha=sha(instance),role_sha=sha(role),outage_evidence_sha=entry_evidence['outage_evidence_sha'],issued_ms=1300,expires_ms=7000))
        packet=dict(chain={k:args[k] for k in CHAIN_FIELDS},supplement=supplement_raw,supplement_release_signature=release.sign(sup.RELEASE_DOMAIN+supplement_raw),supplement_owner_signature=owner.sign(sup.OWNER_DOMAIN+supplement_raw),attestation=stopped_raw,attestation_release_signature=release.sign(att.RELEASE_DOMAIN+stopped_raw),attestation_owner_signature=owner.sign(att.OWNER_DOMAIN+stopped_raw),observed_stopped_raw=stop_raw,observed_inert_raw=inert_raw,expected_evidence=entry_evidence,checkpoint_bytes=checkpoint_bytes,observed_bytes=observed_bytes,checkpoint_sha=sha(checkpoint_bytes),observed_sha=sha(observed_bytes))
        plan=dict(native_restore_proved=True,activation_authorized=False,ledger_writes=0,checkpoint_evidence_sha=sha(checkpoint_bytes),observation_evidence_sha=sha(observed_bytes))
        def no_state(): self.fail('PaperState opened before actual venue provenance')
        with patch('stopped_outage_entry_preflight.time.time_ns',return_value=1500*1000000),patch('paper_incident_validation.plan_current_incident',return_value=plan) as planner:
            for bad in ({'checkpoint_bytes':b'foreign'},{'observed_bytes':b'foreign'},{'supplement_owner_signature':b'wrong'},{'attestation_release_signature':b'wrong'},{'expected_evidence':entry_evidence|{'venue_receipt_sha':h('foreign')}}):
                with self.subTest(entry_drift=tuple(bad)),self.assertRaises((Hold,Refused,ValueError)):
                    run_locked(None,None,no_state,None,None,None,None,None,outage_startup=packet|bad)
            planner.assert_not_called()
            with self.assertRaisesRegex(Refused,'C11_OUTAGE_CURRENT_VENUE_PROVENANCE_UNAVAILABLE'):
                run_locked(None,None,no_state,None,None,None,None,None,outage_startup=packet)
            planner.assert_called_once()
        # Even a future preflight accidentally returning cannot open native state.
        with patch('stopped_outage_entry_preflight.preflight_stopped_outage_entry',return_value=True):
            with self.assertRaisesRegex(Refused,'C11_OUTAGE_ACTIVATION_NOT_ENROLLED'):
                run_locked(None,None,no_state,None,None,None,None,None,outage_startup=packet)

    def test_signed_exact_instance_and_role_not_hidden_namespace(self):
        # The real packaged runtime has this reviewed cryptography dependency.
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        signer=Ed25519PrivateKey.generate()
        owner=Ed25519PrivateKey.generate()
        public=signer.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
        row={key:sha256(key.encode()).hexdigest() for key in selected.HASH_FIELDS}
        row.update({key:[1,i] for i,key in enumerate(selected.ID_FIELDS,1)})
        row.update(schema=selected.SCHEMA,epoch='a'*32,role='rollback',wallet_usdt=1000,
                   dry_run=True,held_count=2,issued_ms=1000,expires_ms=2000,
                   publication=[2,3,4,5],generation_floor=27)
        expected={k:row[k] for k in ('install_sha','reservation_sha','runtime','catalog','role','scope_digest')}
        policy=owner.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
        cgroup='0::/system.slice/docker-'+row['cid']+'.scope\n'
        def check(*, rec=row, want=expected, cg=cgroup, now=1500, domain=selected.DOMAIN):
            raw=canonical(rec)
            return selected.verify(raw,signer.sign(domain+raw),release_key=public,expected=want,cgroup=cg,now=now)
        self.assertEqual(check(),row)
        for kwargs in (
            {'cg':'0::/\n'},{'cg':'0::/unrelated\n'}, {'now':2000}, {'now':999},
            {'rec':row|{'role':'candidate'}}, {'rec':row|{'dry_run':False}},
            {'rec':row|{'prior_cid':row['cid']}}, {'rec':row|{'wallet_usdt':100}},
            {'want':expected|{'scope_digest':'b'*64}}, {'domain':b'other-purpose'},
        ):
            with self.subTest(kwargs=kwargs),self.assertRaisesRegex(Hold,selected.DENIED):
                check(**kwargs)

        fields={'epoch','role','install_sha','reservation_sha','runtime','catalog','scope_digest',
                'state','ledger','journal','writer','control','old_image'}
        approved={k:row[k] for k in fields}|{'schema':'C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1'}
        body=canonical(approved)
        signature=signer.sign(selected.ENROLLMENT_DOMAIN+body)
        policy_signature=owner.sign(selected.POLICY_ENROLLMENT_DOMAIN+body)
        args=dict(public_key=public,policy_key=policy,policy_signature=policy_signature,
                  approved_sha=sha256(body).hexdigest(),grant=row)
        self.assertEqual(selected.verify_role(body,signature,**args),approved)
        for sig, drift in ((signer.sign(selected.DOMAIN+body),args),
                           (signature,args|{'approved_sha':'z'*64}),
                           (signature,args|{'grant':row|{'role':'candidate'}}),
                           (signature,args|{'policy_signature':signer.sign(selected.POLICY_ENROLLMENT_DOMAIN+body)})):
            with self.assertRaisesRegex(Hold,selected.DENIED):
                selected.verify_role(body,sig,**drift)

        grant_sha=sha256(canonical(row)).hexdigest()
        boot={k:row[k] for k in selected.BOOT_FIELDS}|{'schema':'C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1',
                                                       'grant_sha':grant_sha}
        data=canonical(boot)
        proof=owner.sign(selected.BOOT_DOMAIN+data)
        self.assertEqual(selected.verify_boot(data,proof,policy=policy,row=row,grant_sha=grant_sha),boot)
        host=runpy.run_path('/owner-signature-verifier.py')
        grant=canonical(row)
        outer=dict(grant=grant.hex(),signature=signer.sign(selected.DOMAIN+grant).hex(),
                   boot=data.hex(),boot_signature=proof.hex())
        host['verify_capsule_signatures'](outer,public,policy)
        self.assertEqual(host['verify_role_signature'](
            dict(role=body.hex(),signature=signature.hex(),policy_signature=policy_signature.hex()),public,policy),body)
        for corrupt in (outer|{'signature':'11'},outer|{'boot_signature':'22'},
                        outer|{'boot_signature':signer.sign(selected.BOOT_DOMAIN+data).hex()},
                        outer|{'boot':canonical(boot|{'image':'b'*64}).hex()}):
            with self.subTest(corrupt=set(corrupt)),self.assertRaises(PermissionError):
                host['verify_capsule_signatures'](corrupt,public,policy)

        for k in ('image','prior_cid','old_image','backup_sha','bootproof_sha','network_id'):
            with self.subTest(field=k),self.assertRaisesRegex(Hold,selected.DENIED):
                selected.verify_boot(data,proof,policy=policy,row=row|{k:'a'*64},grant_sha=grant_sha)
        with self.assertRaisesRegex(Hold,selected.DENIED):
            selected.verify_boot(data,signer.sign(selected.BOOT_DOMAIN+data),
                                 policy=policy,row=row,grant_sha=grant_sha)

    def test_signed_private_namespace_instance_witness(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        owner, other = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        policy = owner.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        grant = {k:sha256(k.encode()).hexdigest() for k in selected.HASH_FIELDS}
        grant.update({k:[1,i] for i,k in enumerate(selected.ID_FIELDS,1)})
        grant.update(epoch='a'*32, role='candidate', held_count=1, publication=[2,3,4,5],
                     issued_ms=1000, expires_ms=61_000)
        scope = {k:grant[k] for k in selected.INSTANCE_BINDINGS}
        sha = sha256(canonical(grant)).hexdigest()
        local = dict(pid_namespace=[4,8], net_namespace=[4,9], cgroup_namespace=[4,10], start_ticks=222)
        witness = dict(scope, **local, schema=selected.INSTANCE_SCHEMA, grant_sha=sha, host='1'*64,
                       host_pid=1201, host_cgroup='0::/docker/'+grant['cid']+'\n', daemon=[7,6],
                       challenge='2'*64, issued_ms=1200, expires_ms=8000)

        def verify(*, patch_row=None, patch_expected=None, key=owner, domain=selected.INSTANCE_DOMAIN):
            raw = canonical(witness | (patch_row or {}))
            args = dict(policy=policy,grant=grant,grant_sha=sha, local=local,expected_host='1'*64,
                        expected_daemon=[7,6], challenge='2'*64, now=1500) | (patch_expected or {})
            return selected.verify_private_instance(raw,key.sign(domain+raw),**args)

        self.assertEqual(verify(), witness)
        for changes in ({'host_pid':0},{'host_cgroup':'0::/\n'},{'pid_namespace':[4,18]},
                        {'net_namespace':[4,19]},{'cgroup_namespace':[4,20]},{'start_ticks':223},
                        {'challenge':'3'*64},{'daemon':[7,0]},{'daemon':[7,8]},{'host':'3'*64},{'state':[1,99]},
                        {'image':'3'*64},{'extra':True},{'expires_ms':50_000}):
            with self.subTest(changes=changes),self.assertRaisesRegex(Hold,selected.DENIED):
                verify(patch_row=changes)
        for kwargs in ({'key':other},{'domain':selected.BOOT_DOMAIN},{'patch_expected':{'now':8000}},
                       {'patch_expected':{'challenge':'3'*64}},{'patch_expected':{'expected_host':'3'*64}}):
            with self.subTest(kwargs=kwargs),self.assertRaisesRegex(Hold,selected.DENIED):
                verify(**kwargs)

    @unittest.skipUnless(Path('/proc/self/ns/pid').exists(), 'Linux procfs required')
    def test_kernel_instance_identity_not_receipt_input(self):
        actual = selected.proc_instance_identity(Path('/proc')/str(os.getpid()))
        self.assertEqual(set(actual), set(selected.INSTANCE_LOCAL))
        self.assertGreater(actual['start_ticks'], 0)
        for name in ('pid','net','cgroup'):
            st = Path('/proc/self/ns',name).stat()
            self.assertEqual(actual[name+'_namespace'],[st.st_dev,st.st_ino])

    def test_physical_pledge_rechecked_after_writer_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            state=root/'state';state.mkdir()
            control=root/'control';control.mkdir()
            writer=state/'writer';writer.touch(mode=0o600)
            reservation=control/selected.RESERVATION;reservation.touch(mode=0o440)
            def ident(path):
                result=path.stat()
                return [result.st_dev,result.st_ino]
            profile=canonical(dict(schema='C11_SHARED_ACCOUNT_RESERVATION_V1',control=ident(control),
                                   state=ident(state),writer=ident(writer),reservation=ident(reservation)))
            row=dict(control=ident(control),state=ident(state),writer=ident(writer),
                     reservation=ident(reservation),reservation_sha=sha256(profile).hexdigest())
            grant_sha='a'*64
            (control/selected.PROFILE).write_bytes(profile)
            (control/selected.HOLD).write_text(grant_sha+'\n')
            verified=(row,grant_sha)
            def checked(parent,fd,name,limit):
                st=os.fstat(fd)
                self.assertTrue(os.path.samestat(st,os.stat(name,dir_fd=parent,follow_symlinks=False)))
                self.assertLessEqual(st.st_size,limit)
                return st
            with patch.multiple(selected,CONTROL=str(control)), patch.object(selected,'_owned_file',side_effect=checked), \
                    patch.object(selected,'_mount'),patch.object(selected,'read_current',return_value=verified):
                with reservation.open('rb') as owner,writer.open('r+b') as native:
                    fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with selected.selected_admission(state,verified) as inode:
                        fcntl.flock(native,fcntl.LOCK_EX|fcntl.LOCK_NB)
                        self.assertEqual(inode,tuple(ident(writer)))
                    fcntl.flock(owner,fcntl.LOCK_UN)
                    with self.assertRaisesRegex(Hold,selected.DENIED):
                        selected.require_live_pledge(state,verified)
                    fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with self.assertRaisesRegex(Hold,selected.DENIED):
                        with selected.selected_admission(state,verified):
                            fcntl.flock(owner,fcntl.LOCK_UN)

    def test_existing_native_account_preserves_held_and_refuses_unconfirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            ledger=root/'trades.c11.paper.sqlite'
            journal=root/'intents.sqlite'
            writer=root/'c11-paper.writer.lock'
            writer.touch(mode=0o600)
            for p,script in (
                (ledger,'CREATE TABLE trades(id,is_open);INSERT INTO trades VALUES(17,1);CREATE TABLE orders(ft_is_open)'),
                (journal,'''CREATE TABLE intents(kind,ref);CREATE TABLE c11_paper_buy_precommit(id);
                    CREATE TABLE c11_route_exit(ref);CREATE TABLE c11_slot_claim(close_ms);
                    INSERT INTO c11_slot_claim VALUES(NULL);'''),
            ):
                with sqlite3.connect(p) as db:db.executescript(script)
                db.close()
                p.chmod(0o600)
            def digest(path):
                fd=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
                try:return sha256(''.join(row+'\n' for row in fd.iterdump()).encode()).hexdigest()
                finally:fd.close()
            def ident(path):
                s=path.stat();return [s.st_dev,s.st_ino]
            with writer.open('r+b') as lock, patch.multiple(outer_seed_lock,ROOT=root,LEDGER=ledger,LOCK=writer):
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                row=dict(writer=ident(writer),ledger=ident(ledger),journal=ident(journal),held_count=1,
                         trades_sha=digest(ledger),journal_sha=digest(journal))
                before=ledger.read_bytes(),journal.read_bytes()
                selected.verify_locked_account(row)
                self.assertEqual(before,(ledger.read_bytes(),journal.read_bytes()))
                with self.assertRaisesRegex(Hold,selected.DENIED):
                    selected.verify_locked_account(row|{'held_count':0})
                with sqlite3.connect(journal) as db:db.execute("INSERT INTO intents VALUES('entry',NULL)")
                db.close()
                with self.assertRaisesRegex(Hold,selected.DENIED):
                    selected.verify_locked_account(row|{'journal_sha':digest(journal)})
                with sqlite3.connect(journal) as db:db.execute("DELETE FROM intents")
                db.close()
            row |= dict(runtime='c'*64,catalog='d'*64,nonce='e'*64,epoch='f'*32)
            row['journal_sha']=digest(journal)
            checked=(row,sha256(canonical(row)).hexdigest())
            # The signed receipt/credential test above covers read_current
            # verification; this boundary fixture supplies its parsed result
            # and uses the real PaperState, native DB checks and O_EXCL marker.
            with patch.multiple(paper_runtime,ROOT=root,LOCK=writer,TRADE_DB=ledger,
                                AUDIT_DB=root/'startup.c11.sqlite'), \
                    patch.multiple(outer_seed_lock,ROOT=root,LEDGER=ledger,LOCK=writer), \
                    patch.multiple(one_shot,ROOT=root,LEDGER=ledger,LOCK=writer), \
                    patch('paper_runtime.private_mount'), patch('outer_seed_lock.mode',return_value='tmpfs'), \
                    patch.object(selected,'read_current',return_value=checked), \
                    patch.object(selected,'require_live_pledge') as live, \
                    patch.object(selected,'selected_admission',return_value=nullcontext(tuple(ident(writer)))):
                with paper_runtime.PaperState(require_existing=True,selected_grant=checked) as state:
                    outer=outer_seed_lock.ExistingOuterWriter(state,review_catalog=root/'review.json',
                        review_pin=row['catalog'],runtime_manifest_sha=row['runtime'],
                        expected_manifest_sha=row['runtime'],isolated_test=True)
                    scope=SimpleNamespace(outer=outer)
                    proof=one_shot.SelectedPaperOneShot(scope,checked,row['runtime'],row['catalog'],lambda:1500)
                    proof.check_lineage(state)
                    marker=root/('c11-compatible-six.review-'+row['nonce']+'.consumed')
                    live.side_effect=Hold(selected.DENIED)
                    with self.assertRaisesRegex(Hold,selected.DENIED):
                        proof.consume(state)
                    self.assertFalse(marker.exists())
                    # Failure after closing the launch pledge leaves the
                    # durable marker used and must not issue a second writer.
                    def owner_released_after_fsync(*_):
                        if marker.exists():raise Hold(selected.DENIED)
                    live.side_effect=owner_released_after_fsync
                    with self.assertRaisesRegex(Hold,selected.DENIED):
                        proof.consume(state)
                    self.assertTrue(marker.exists())
                    live.side_effect=None
                    with self.assertRaisesRegex(Hold,'C11_AUTHORIZATION_ALREADY_USED_OR_UNCERTAIN'):
                        proof.consume(state)
                    with writer.open('r+b') as rival:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(rival,fcntl.LOCK_EX|fcntl.LOCK_NB)



    def test_ack_bytes_do_not_publish_until_the_final_pledge_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            reservation=root/'root-reservation';reservation.touch()
            writer=root/'canonical-writer';writer.touch()
            name='fixture.ready'
            marker=b'already-fsynced-native-ack'
            checks=[]
            with reservation.open('r+b') as owner, writer.open('r+b') as worker:
                fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
                fcntl.flock(worker,fcntl.LOCK_EX|fcntl.LOCK_NB)
                def check_pledge():
                    checks.append(True)
                    with reservation.open('r+b') as rival:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(rival,fcntl.LOCK_SH|fcntl.LOCK_NB)
                    self.assertFalse((root/(name+'.commit')).exists())
                    if len(checks)==2:
                        self.assertEqual((root/name).read_bytes(),marker)
                        # The owner sees a slow in-flight ACK as absent,
                        # not as a failed launch or permission to retry.
                        with self.assertRaises(FileNotFoundError):
                            (root/(name+'.commit')).stat()
                one_shot.publish_selected_ready(root,name,marker,lambda:None,check_pledge)
                self.assertEqual(len(checks),2)
                self.assertEqual((root/(name+'.commit')).stat().st_size,0)
                with self.assertRaises(FileExistsError):
                    one_shot.publish_selected_ready(root,name,b'foreign',lambda:None,lambda:None)
                self.assertEqual((root/name).read_bytes(),marker)


if __name__=='__main__':unittest.main()
