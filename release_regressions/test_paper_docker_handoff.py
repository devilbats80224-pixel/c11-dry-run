"""Only the explicitly approved paper-only Docker path can bypass extra release signing."""
import unittest
from unittest.mock import Mock

from host_release_readiness import ReadinessError

class DockerPaperHandoffTests(unittest.TestCase):
    def test_two_approved_paper_images_use_same_docker_path_without_signing(self):
        from paper_docker_handoff import overlay_files, prepare_seal, verified_handoff
        scope = {'runtime_scope': {'publication_binding': 'fixture'}, 'history_quarantine': []}
        before = {'state': 'EXACT_READONLY_RESTORE', 'source_db_versions_stable': True,
                  'open': 1, 'orders_open': 0, 'unconfirmed': 0, 'ledger_binding': 'a'*64,
                  'held_position_fingerprint': 'b'*64,
                  'restored_full_logical_hashes': dict.fromkeys(('trades.c11.paper.sqlite','intents.sqlite'),'c'*64)}
        known = lambda c: 'sha256:'+c*64
        offline = {'state': 'NATIVE_OFFLINE_STARTUP_VERIFIED', 'scope': scope, 'dry_run': True,
                   'candidate_runtime': '1'*64, 'catalog_digest': '2'*64}
        confirm_authority = Mock(return_value=True)
        verify_scope = Mock(return_value=scope)
        for candidate, parent in (('d','e'),('f','d')):
            ci={'state':'CHECKS_VERIFIED_NOT_AUTHORIZED','verified_local_image_id':known(candidate),
                'merged':candidate*40,
                'attestation':'GITHUB_RELEASE_PROVENANCE_VERIFIED_NOT_AUTHORIZED'}
            outcome=verified_handoff(ci, before, before, known(parent), dict(offline,image=known(candidate)),
                                     read_scope=verify_scope, authorizes=confirm_authority)
            self.assertEqual(outcome['image'],known(candidate))
            self.assertEqual(outcome['open'],1)
        self.assertEqual(confirm_authority.call_count,2)
        from hashlib import sha256
        import json
        plan, blob, pin = prepare_seal(ci,before,before,known('d'),dict(offline,image=known('f')),
            read_scope=verify_scope,authorizes=confirm_authority,verified_runtime='1'*64,
            verified_catalog='2'*64,now_ms=1000)
        proof=json.loads(blob)['paper_record']
        self.assertEqual(pin,sha256(blob).hexdigest())
        self.assertTrue(proof['dry_run'])
        self.assertEqual((plan['image'],proof['ledger_digest']),(known('f'),'a'*64))
        stage=f"AUTH_SHA=None\nRUNTIME_SHA={'1'*64!r}\nCATALOG_SHA={'2'*64!r}\n".encode('ascii')
        alias='c11-reviewed-overlay:'+'f'*12+'-'+'a'*16
        bundle=overlay_files(known('f'),known('f'),alias,stage,blob,pin)
        self.assertEqual(set(bundle),{'Dockerfile','stage_pin.py','docker_paper_handoff.json'})
        self.assertIn(pin.encode('ascii'),bundle['stage_pin.py'])
        with self.assertRaises(ReadinessError):
            overlay_files(known('e'),known('f'),alias,stage,blob,pin)
        with self.assertRaises(ReadinessError):
            overlay_files(known('f'),known('f'),alias,stage,blob+b' ',pin)

        with self.assertRaisesRegex(ReadinessError, 'C11_HOST_PAPER_CHANGED_BEFORE_START'):
            verified_handoff(ci, before, dict(before,ledger_binding='0'*64), known('d'),
                             dict(offline,image=known('f')), read_scope=verify_scope,
                             authorizes=confirm_authority)
        with self.assertRaises(ReadinessError):
            verified_handoff(ci, before, dict(before,orders_open=1), known('d'),dict(offline,image=known('f')),
                             read_scope=verify_scope, authorizes=confirm_authority)
        with self.assertRaises(ReadinessError):
            verified_handoff(ci, before, before, known('d'),dict(offline,image=known('f'),dry_run=False),
                             read_scope=verify_scope, authorizes=confirm_authority)
        with self.assertRaises(ReadinessError):
            verified_handoff(ci, before, before, known('d'),dict(offline,image=known('f')),
                             read_scope=verify_scope, authorizes=lambda _: False)

    def test_new_account_staging_does_not_bind_incumbent_or_publisher_as_writer(self):
        from paper_docker_handoff import plan_created_fresh_paper_container
        from pin_postmerge_parent import fresh_overlay_files
        from independent_release_review import digest
        import json
        old,new='sha256:'+'7'*64,'sha256:'+'8'*64
        app=dict(Image=old,Path='python',Args=['-B','/opt/c11_owned_modules/release_stage.py'],
                 Mounts=[dict(Destination='/c11-paper',Type='volume',Name='verified-paper',RW=True),
                         dict(Destination='/oi20-docker-publication',Type='volume',Name='verified-oi',RW=False)],
                 Config=dict(User='1000:2000',Tty=False,Env=[
                    'PYTHONPATH=/freqtrade:/opt/c11_worker:/opt/c11_worker/ports:/opt/c11_worker/sizing:/opt/c11_worker/strategy:/opt/c11:/opt/c11/transport']),
                 HostConfig=dict(Privileged=False,ReadonlyRootfs=True,NetworkMode='public-paper',
                                 CapDrop=['ALL'],CapAdd=None,SecurityOpt=['no-new-privileges'],
                                 RestartPolicy={'Name':'no'},PublishAllPorts=False,PortBindings={},
                                 Memory=512*1024*1024,MemorySwap=1024*1024*1024,
                                 NanoCpus=750000000,PidsLimit=48,CgroupnsMode='private',
                                 Tmpfs={'/tmp':'rw,nosuid,nodev,noexec,size=32m,mode=1777'}),
                 State=dict(Status='created',Running=False))
        expected=dict(candidate_runtime='1'*64,catalog_digest='2'*64,scope=dict(mode='FRESH_PAPER_EPOCH_V1',
                       dry_run=True,new_volume_identity='4'*64,native_row_zero_proof_sha='5'*64))
        proof=dict(state='FRESH_NATIVE_EMPTY_READONLY',name='target-paper',volume_identity='4'*64,
                   proof_sha='5'*64,trades=0,orders=0,pending=0,held=0)
        kwargs=dict(verified_predecessor_image=old,final_image=new,fresh_volume='target-paper',
                    host_input_volume='signed-input',expected=expected,read_fresh_volume=lambda _: proof.copy())
        rendered=plan_created_fresh_paper_container(app,**kwargs)
        self.assertEqual(rendered[:3],('docker','create','--interactive'))
        self.assertNotIn('--mount=type=volume,src=verified-paper,dst=/c11-paper',rendered)
        self.assertIn('--mount=type=volume,src=target-paper,dst=/c11-paper',rendered)
        self.assertIn('--mount=type=volume,src=verified-oi,dst=/oi20-docker-publication,readonly',rendered)
        self.assertIn('--mount=type=volume,src=signed-input,dst=/run/c11-paper-handoff,readonly',rendered)
        for other in ('verified-paper','verified-oi','signed-input'):
            with self.assertRaises(ReadinessError):
                plan_created_fresh_paper_container(app,**(kwargs|{'fresh_volume':other}))
        with self.assertRaises(ReadinessError):
            plan_created_fresh_paper_container(app,**(kwargs|{'read_fresh_volume':lambda _:proof|{'held':1}}))
        trust=dict(schema='C11_FRESH_DETACHED_TRUST_V1',release_public_key='7'*64,
                   policy_public_key='8'*64,history_quarantine=['PREDECESSOR'])
        enc=lambda i:json.dumps(i,sort_keys=True,separators=(',',':')).encode()
        stage=f"AUTH_SHA=None\nRUNTIME_SHA={'1'*64!r}\nCATALOG_SHA={'2'*64!r}\n".encode()
        alias='c11-reviewed-overlay:'+'8'*12+'-'+'a'*16
        files=fresh_overlay_files(new,new,stage,enc(trust),enrolled_digest=digest(trust),
                                 verified_local_alias=alias,expected=expected)
        self.assertIn(b'FRESH_TRUST_SHA',files['stage_pin.py'])
        self.assertEqual(files['fresh_public_trust.json'],enc(trust))
        for bad in (trust|{'schema':'C11_STANDING_ENTRY_TRUST_V1'},trust|{'policy_public_key':'7'*64}):
            with self.assertRaises(ValueError):
                fresh_overlay_files(new,new,stage,enc(bad),enrolled_digest=digest(bad),
                                    verified_local_alias=alias,expected=expected)

    def test_fresh_envelope_binds_independent_backup_ticket_and_public_mount(self):
        from paper_docker_handoff import prepare_fresh_detached_input
        from independent_release_review import digest
        from hashlib import sha256
        import json
        enc=lambda i:json.dumps(i,sort_keys=True,separators=(',',':')).encode()
        mount=(1,2,3,4)
        query='ef5fea69e4bea1b579e2857dcf8dcc65f7516edecad0e0310a7b3a2ff377b815'
        public=sha256(enc(['docker-oi20-v1',query,*mount])).hexdigest()
        backup={'snapshot':'independent-fixture'}
        scope=dict(mode='FRESH_PAPER_EPOCH_V1',dry_run=True,old_snapshot_receipt_sha=digest(backup),
                   publication_binding=public)
        release=b'r'*32
        trust=dict(schema='C11_FRESH_DETACHED_TRUST_V1',release_public_key=release.hex())
        ticket=dict(schema='C11_PAPER_FRESH_EPOCH_RELEASE_V1',operation='paper_only_fresh_epoch',
                    issuer=sha256(release).hexdigest(),scope_digest=digest(scope),issued_ms=100,expires_ms=500)
        sig=b'fixture-only'
        signed=dict(state='FRESH_PAPER_SIGNED_NOT_STARTED',expected={'scope':scope},ticket=enc(ticket).hex(),
                    signature=sig.hex(),enrolled_trust_sha=digest(trust))
        params=dict(backup=backup,publication_mount=mount,trust=trust,now_ms=200,
                    verify_ticket=lambda raw,s,key,expected,now:(raw,s,key,expected,now)==
                        (enc(ticket),sig,release,signed['expected'],200))
        out=json.loads(prepare_fresh_detached_input(signed,**params))
        self.assertEqual(out['schema'],'C11_DOCKER_FRESH_REVIEW_V1')
        self.assertEqual(out['publication_mount'],list(mount))
        for bad in (dict(publication_mount=(1,2,3,5)),dict(backup={}),dict(now_ms=500)):
            with self.assertRaises(ReadinessError):
                prepare_fresh_detached_input(signed,**(params|bad))
        with self.assertRaises(ReadinessError):
            prepare_fresh_detached_input(signed|{'ticket':enc(ticket|{'operation':'paper_only_cutover'}).hex()},
                                         **params)

    def test_stopped_container_matches_fixed_native_paper_boundary(self):
        from copy import deepcopy
        from paper_docker_handoff import verify_created_paper_container
        image='sha256:'+'7'*64
        app=dict(Image=image,Path='python',Args=['-B','/opt/c11_owned_modules/release_stage.py'],
                 Mounts=[dict(Destination='/c11-paper',Type='volume',Name='verified-paper',RW=True),
                         dict(Destination='/oi20-docker-publication',Type='volume',Name='verified-oi',RW=False)],
                 Config=dict(User='1000:2000',Tty=False,Env=[
                    'PYTHONPATH=/freqtrade:/opt/c11_worker:/opt/c11_worker/ports:/opt/c11_worker/sizing:/opt/c11_worker/strategy:/opt/c11:/opt/c11/transport']),
                 HostConfig=dict(Privileged=False,ReadonlyRootfs=True,NetworkMode='public-paper',
                                 CapDrop=['ALL'],CapAdd=None,SecurityOpt=['no-new-privileges'],
                                 RestartPolicy={'Name':'no'},PublishAllPorts=False,PortBindings={},
                                 Memory=512*1024*1024,MemorySwap=1024*1024*1024,
                                 NanoCpus=750000000,PidsLimit=48,CgroupnsMode='private',
                                 Tmpfs={'/tmp':'rw,nosuid,nodev,noexec,size=32m,mode=1777'}),
                 State=dict(Status='created',Running=False))
        inherited = deepcopy(app['HostConfig'])
        def check(x):
            return verify_created_paper_container(x,final_image=image,original_volume='verified-paper',
                publication_volume='verified-oi',existing_public_network='public-paper',
                verified_predecessor_hostconfig=inherited)
        self.assertEqual(check(app),'C11_DOCKER_PRESTART_CONFIG_VERIFIED_NOT_STARTED')
        from paper_docker_handoff import plan_created_paper_container
        argv=plan_created_paper_container(app, verified_predecessor_image=image,
                                          final_image='sha256:'+'a'*64)
        self.assertEqual(argv[:2],('docker','create'))
        self.assertEqual(argv[-1],'sha256:'+'a'*64)
        self.assertIn('--cpus=0.75',argv)
        self.assertIn('--pids-limit=48',argv)
        self.assertIn('--network=public-paper',argv)
        self.assertIn('--mount=type=volume,src=verified-oi,dst=/oi20-docker-publication,readonly',argv)
        self.assertNotIn('start',argv)
        detached='verified-input-new'
        with_mount=plan_created_paper_container(app,verified_predecessor_image=image,
                            final_image='sha256:'+'a'*64,host_input_volume=detached)
        self.assertIn('--mount=type=volume,src='+detached+',dst=/run/c11-paper-handoff,readonly',with_mount)
        attached=deepcopy(app)
        attached['Mounts'].append(dict(Destination='/run/c11-paper-handoff',Type='volume',Name=detached,RW=False))
        self.assertEqual(verify_created_paper_container(attached,final_image=image,
            original_volume='verified-paper',publication_volume='verified-oi',existing_public_network='public-paper',
            verified_predecessor_hostconfig=inherited,host_input_volume=detached),
            'C11_DOCKER_PRESTART_CONFIG_VERIFIED_NOT_STARTED')
        with self.assertRaises(ReadinessError):
            plan_created_paper_container(attached,verified_predecessor_image=image,
                              final_image='sha256:'+'a'*64,host_input_volume=detached)
        next_args=plan_created_paper_container(attached,verified_predecessor_image=image,
                            final_image='sha256:'+'a'*64,host_input_volume='verified-next-input')
        self.assertFalse(any(detached in arg for arg in next_args))
        for incorrect in ('verified-paper','verified-oi','/tmp/mutable-file'):
            with self.subTest(incorrect=incorrect), self.assertRaises(ReadinessError):
                plan_created_paper_container(app,verified_predecessor_image=image,
                                final_image='sha256:'+'a'*64,host_input_volume=incorrect)
        attached['Mounts'][-1]['RW']=True
        with self.assertRaises(ReadinessError):
            verify_created_paper_container(attached,final_image=image,original_volume='verified-paper',
                publication_volume='verified-oi',existing_public_network='public-paper',
                verified_predecessor_hostconfig=inherited,host_input_volume=detached)
        for patch in ({'Image':'sha256:'+'b'*64},
                      {'Mounts':[dict(Destination='/c11-paper',Type='bind',Source='/somewhere',RW=True)]},
                      {'HostConfig':dict(inherited,NetworkMode='host')}):
            with self.subTest(predecessor=patch),self.assertRaises(ReadinessError):
                plan_created_paper_container(dict(app,**patch),verified_predecessor_image=image,
                                             final_image='sha256:'+'a'*64)
        for malformed in (None, [], 'not-a-config'):
            with self.subTest(malformed=malformed),self.assertRaisesRegex(ReadinessError,'PREDECESSOR_NOT_PINNED'):
                plan_created_paper_container(dict(app,Config=malformed),verified_predecessor_image=image,
                                             final_image='sha256:'+'a'*64)
        default_oom=deepcopy(app)
        default_oom['HostConfig']['OomKillDisable']=False
        self.assertEqual(check(default_oom),'C11_DOCKER_PRESTART_CONFIG_VERIFIED_NOT_STARTED')
        for path,key,value in (('State','Running',True),('HostConfig','Privileged',True),
                               ('HostConfig','NetworkMode','host'),('Config','Env',['FREQTRADE__ROGUE=true']),
                               ('HostConfig','Memory',0),('HostConfig','NanoCpus',1000000000),
                               ('HostConfig','PidsLimit',0),('HostConfig','Tmpfs',{'/tmp':'rw'}),
                               ('HostConfig','Devices',[{'PathOnHost':'/dev/random'}]),
                               ('HostConfig','OomKillDisable',True)):
            bad=deepcopy(app)
            bad[path][key]=value
            with self.subTest(key=key),self.assertRaises(ReadinessError):
                check(bad)
        bad=deepcopy(app)
        bad['Mounts'][0]['Name']='wrong-ledger'
        with self.assertRaises(ReadinessError):
            check(bad)
        from paper_docker_handoff import stage_verified_paper_container
        cid='9'*64
        prev=deepcopy(app)
        prev['Image']='sha256:'+'6'*64
        restored={'state':'EXACT_READONLY_RESTORE','source_db_versions_stable':True,'ledger_binding':'a'*64,'orders_open':0,'unconfirmed':0}
        actual=dict(app,Id=cid)
        create=Mock(return_value=cid)
        observe=Mock(return_value=actual)
        read=Mock(return_value=restored)
        writers=Mock(return_value=())
        # Exercise a second distinct image through the identical path and ledger.
        for new_image in (image,'sha256:'+'8'*64):
            actual['Image']=new_image
            self.assertEqual(stage_verified_paper_container(prev,
                verified_predecessor_image=prev['Image'],final_image=new_image,
                read_verified_configuration=lambda:deepcopy(prev),
                verified_ledger=restored,read_verified_ledger=read,
                list_writers=writers,create_container=create,inspect_container=observe)['container'],cid)
            self.assertEqual(create.call_args.args[0][-1],new_image)
            prev['Image']=new_image
        create.reset_mock()
        writers.return_value=('1'*64,)
        with self.assertRaisesRegex(ReadinessError,'ACTIVE_WRITER'):
            stage_verified_paper_container(prev,verified_predecessor_image=prev['Image'],
                final_image=image,read_verified_configuration=lambda:deepcopy(prev),
                verified_ledger=restored,read_verified_ledger=read,
                list_writers=writers,create_container=create,inspect_container=observe)
        create.assert_not_called()
        writers.return_value=()
        read.side_effect=[restored,dict(restored,unconfirmed=1)]
        actual['Image']=image
        with self.assertRaisesRegex(ReadinessError,'LEDGER_CHANGED'):
            stage_verified_paper_container(prev,verified_predecessor_image=prev['Image'],
                final_image=image,read_verified_configuration=lambda:deepcopy(prev),
                verified_ledger=restored,read_verified_ledger=read,
                list_writers=writers,create_container=create,inspect_container=observe)

    def test_final_image_proofs_keep_isolated_and_incumbent_ledgers_separate(self):
        from paper_docker_handoff import verify_final_image_proofs
        image='sha256:'+'c'*64
        scope='d'*64
        isolated=dict(state='NATIVE_ISOLATED_ORIGINAL_DECISION', image=image, scope_digest=scope,
                      dry_run=True, ledger_binding='e'*64, decision_count=1)
        incumbent=dict(state='NATIVE_CANONICAL_READONLY', image=image, scope_digest=scope,
                       dry_run=True, ledger_binding='f'*64, orders_open=0, unconfirmed=0)
        receipt=verify_final_image_proofs(image, scope, 'f'*64, isolated, incumbent)
        self.assertEqual(receipt['state'],'PAPER_FINAL_IMAGE_PROOFS_MATCH_NOT_STARTED')
        for patch in (dict(ledger_binding='f'*64),dict(image='sha256:'+'a'*64),
                      dict(scope_digest='0'*64),dict(dry_run=False),dict(decision_count=0)):
            with self.subTest(patch=patch),self.assertRaises(ReadinessError):
                verify_final_image_proofs(image,scope,'f'*64,dict(isolated,**patch),incumbent)
        for patch in (dict(ledger_binding='e'*64),dict(orders_open=1),dict(unconfirmed=1),
                      dict(state='NATIVE_ISOLATED_ORIGINAL_DECISION')):
            with self.subTest(patch=patch),self.assertRaises(ReadinessError):
                verify_final_image_proofs(image,scope,'f'*64,isolated,dict(incumbent,**patch))


class OccupiedShutdownParityTests(unittest.TestCase):
    def setUp(self):
        from hashlib import sha256
        import sqlite3

        def tradebook():
            db = sqlite3.connect(':memory:')
            self.addCleanup(db.close)
            db.executescript("""
                CREATE TABLE trades(id INTEGER PRIMARY KEY, pair TEXT NOT NULL, is_open INTEGER NOT NULL,
                                    amount REAL, open_rate REAL, max_rate REAL, stop_loss REAL);
                CREATE TABLE orders(id INTEGER PRIMARY KEY, ft_trade_id INTEGER NOT NULL,
                                    ft_is_open INTEGER NOT NULL, status TEXT NOT NULL);
                CREATE TABLE trade_custom_data(id INTEGER PRIMARY KEY, value TEXT);
                INSERT INTO trades VALUES(13,'ALPHA/USDT:USDT',1,234,0.006149,0.006199,0.005781);
                INSERT INTO trades VALUES(14,'BETA/USDT:USDT',1,4463.4,0.02737,0.02767,0.02573);
                INSERT INTO orders VALUES(3,13,0,'closed'),(4,14,0,'closed');
                INSERT INTO trade_custom_data VALUES(1,'retained');
                """)
            return db

        self.b, self.a = tradebook(), tradebook()
        self.a.execute('UPDATE trades SET max_rate=0.02768 WHERE id=14')
        self.digest = lambda db: sha256(''.join(row+'\n' for row in db.iterdump()).encode()).hexdigest()
        self.risk = [[13, 2000, 2000, 'e'*64], [14, 2000, 2000, 'f'*64]]
        self.prices = {(14, 'BETA/USDT:USDT'): ['0.02768']}

    def proof(self, db):
        return dict(state='EXACT_READONLY_RESTORE', source_db_versions_stable=True, open=2,
                    orders_open=0, unconfirmed=0, ledger_binding='a'*64,
                    held_position_fingerprint='b'*64, held_risk=self.risk,
                    restored_full_logical_hashes={'trades.c11.paper.sqlite': self.digest(db),'intents.sqlite':'c'*64})

    def run_exact(self, **overrides):
        from paper_docker_handoff import reconcile_shutdown_mark_only
        x = dict(before=self.proof(self.b), stopped=self.proof(self.a), before_book=self.b,
                 stopped_book=self.a, accepted_quotes=self.prices)
        return reconcile_shutdown_mark_only(**dict(x, **overrides))

    def test_shutdown_commits_one_authentic_native_high_preserving_every_other_field(self):
        from host_release_readiness import compare_paper_snapshot
        with self.assertRaisesRegex(ReadinessError, 'C11_HOST_PAPER_CHANGED_BEFORE_START'):
            compare_paper_snapshot(self.proof(self.b), self.proof(self.a))
        self.assertEqual(self.run_exact(), (14,))
        self.assertEqual(self.a.execute('SELECT max_rate FROM trades WHERE id=14').fetchone(), (0.02768,))

    def test_max_without_matching_original_market_observation_is_refused(self):
        for prices in ({}, {(14, 'OTHER'): ['0.02768']}, {(14,'BETA/USDT:USDT'): ['0.02769']}):
            with self.subTest(prices=prices), self.assertRaisesRegex(ReadinessError, 'C11_STOPPED_MARK_UNATTESTED'):
                self.run_exact(accepted_quotes=prices)

    def test_book_rejects_trade_order_or_nontrade_metadata_drift(self):
        for sql in ('UPDATE trades SET amount=0 WHERE id=14','UPDATE trades SET open_rate=0.02768 WHERE id=14',
                    'UPDATE trades SET stop_loss=0.02 WHERE id=14','UPDATE orders SET status=\'open\' WHERE id=4',
                    'UPDATE trade_custom_data SET value=\'changed\'','DELETE FROM orders WHERE id=4',
                    'INSERT INTO orders VALUES(5,14,0,\'closed\')'):
            with self.subTest(sql=sql):
                self.a.execute('SAVEPOINT exact_case')
                self.a.execute(sql)
                with self.assertRaisesRegex(ReadinessError, 'C11_STOPPED_BOOK_NON_MARK_CHANGE'):
                    self.run_exact()
                self.a.execute('ROLLBACK TO exact_case')
                self.a.execute('RELEASE exact_case')

    def test_fails_closed_on_pending_new_intent_risk_or_unpinned_book(self):
        for change in ({'orders_open':1},{'unconfirmed':1},{'held_risk':[]},{'open':1},
                       {'ledger_binding':'0'*64},{'held_position_fingerprint':'0'*64},
                       {'restored_full_logical_hashes':{'trades.c11.paper.sqlite':'0'*64,'intents.sqlite':'c'*64}},
                       {'restored_full_logical_hashes':{'trades.c11.paper.sqlite':self.digest(self.a),'intents.sqlite':'0'*64}}):
            with self.subTest(change=change), self.assertRaises(ReadinessError):
                self.run_exact(stopped=dict(self.proof(self.a),**change))

    def test_decreasing_max_still_refused_even_if_price_was_observed(self):
        self.a.execute('UPDATE trades SET max_rate=0.02766 WHERE id=14')
        with self.assertRaisesRegex(ReadinessError, 'C11_STOPPED_MARK_UNATTESTED'):
            self.run_exact(accepted_quotes={(14,'BETA/USDT:USDT'): ['0.02766']})
