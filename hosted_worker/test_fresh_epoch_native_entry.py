"""Exact packaged fresh admission through original writer and startup config."""
from contextlib import closing,contextmanager
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from binding import Hold,canonical,load
from fresh_epoch_receipt import POLICY_SCHEMA,PURPOSE,SCHEMA
from startup_status import ARCHIVE,LEDGER
import stage_pin


class FreshNativeEntry(TestCase):
    def test_new_signed_epoch_reaches_native_config_without_copying_prior_ledger(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as Key
        from freqtrade.persistence import init_db,Trade
        from freqtrade.resolvers import StrategyResolver
        from causal_bars import CausalBars
        from native_position_observer import NativePositionObserver
        from paper_runtime import PaperState,verify_native_exchange,verify_state_file
        from outer_seed_lock import ScopedSeedFactory,mode
        from one_shot import FreshDockerPaperOneShot
        from standing_launch_wire import PolicyWire
        from history_factory_admission import FactoryAdmission
        from paper_standalone_entry import startup_config
        from v4_entry import run_locked

        self.assertEqual(mode(),'tmpfs')
        root=Path('/c11-paper')
        ledger=root/LEDGER
        self.assertFalse(ledger.exists())
        prior=Path('/tmp/fresh-ci-retired.sqlite')
        with closing(sqlite3.connect(prior)) as db,db:
            db.execute('CREATE TABLE old_trades (id INTEGER PRIMARY KEY)')
            db.execute('INSERT INTO old_trades VALUES (17)')
        old=sha256(prior.read_bytes()).hexdigest()
        backup=canonical({'fixture_old_ledger_sha':old})
        with PaperState():
            init_db('sqlite:///'+str(ledger))
            Trade.session.remove()
            Trade.session.get_bind().dispose()
            with closing(sqlite3.connect(ledger)) as db:
                self.assertEqual(db.execute('PRAGMA journal_mode=DELETE').fetchone(),('delete',))
            CausalBars(root/'causal-candles.sqlite').db.close()
            NativePositionObserver(root,ledger).store.db.close()

        def identity(path):
            st=path.stat()
            return [st.st_dev,st.st_ino]
        binding='a'*64
        scope=dict(mode='FRESH_PAPER_EPOCH_V1',dry_run=True,wallet_usdt=1000,
                   old_snapshot_receipt_sha=sha256(backup).hexdigest(),new_volume_identity='b'*64,
                   ledger_identity=identity(ledger),lock_identity=identity(root/'c11-paper.writer.lock'),
                   archive_identity=identity(root/ARCHIVE),native_row_zero_proof_sha='c'*64,
                   publication_binding=binding,generation_floor=8)
        expected=dict(scope=scope,candidate_runtime=stage_pin.RUNTIME_SHA,catalog_digest=stage_pin.CATALOG_SHA,
                      ci_evidence='d'*64,rollback_image='sha256:'+'e'*64,owner_nonce='f'*64,
                      policy_digest='1'*64,policy_revision=3)
        release,policy=Key.generate(),Key.generate()
        rk,pk=release.public_key().public_bytes_raw(),policy.public_key().public_bytes_raw()
        raw=canonical({k:v for k,v in expected.items() if k!='scope'} |
                      dict(schema=SCHEMA,operation=PURPOSE,issuer=sha256(rk).hexdigest(),
                           scope_digest=sha256(canonical(scope)).hexdigest(),issued_ms=100,expires_ms=900))
        req_r,req_w=os.pipe()
        rsp_r,rsp_w=os.pipe()
        calls=[]
        def broker():
            with os.fdopen(req_r,'rb') as request,os.fdopen(rsp_w,'wb') as reply:
                for line in request:
                    ask=load(line.rstrip(b'\n'),2048)
                    calls.append(ask['schema'])
                    base=dict(operation=PURPOSE,owner_nonce=expected['owner_nonce'],ticket_sha256=sha256(raw).hexdigest(),
                              challenge=ask['challenge'])
                    if len(calls)==1:
                        payload=canonical(base | dict(schema=POLICY_SCHEMA,state='active',observed_ms=300,expires_ms=800))
                        wire='C11_POLICY_REPLY_V1'
                    else:
                        payload=canonical(base | dict(schema='C11_PAPER_FRESH_EPOCH_CONSUMED_V1',
                            new_volume_identity=scope['new_volume_identity'],
                            scope_digest=sha256(canonical(scope)).hexdigest(),at_ms=500))
                        wire='C11_FRESH_POLICY_CONSUME_REPLY_V1'
                    reply.write(canonical(dict(schema=wire,status=payload.hex(),signature=policy.sign(payload).hex()))+b'\n')
                    reply.flush()
        thread=Thread(target=broker)
        thread.start()
        self.addCleanup(thread.join,3)
        self.addCleanup(os.close,rsp_r)
        self.addCleanup(os.close,req_w)
        events=[]
        @contextmanager
        def intake(mount,floor,pub):
            self.assertEqual((floor,pub),(8,binding))
            yield SimpleNamespace(read=lambda:[SimpleNamespace(pair='TEST/USDT:USDT')]),object()
        self_outer=self
        class ProbeWorker:
            def __init__(self,config,other,feed,obs):
                strategy=StrategyResolver.load_strategy(config)
                self.native=verify_native_exchange()
                # Compose exact managed strategy + clean ledger admission with the
                # actual exchange adapter. No network opened and no venue identity
                # is needed, independently of the formal internal release roles.
                from c11_paper_exchange import C11PaperExchange
                from freqtrade.exchange.binance import Binance
                from freqtrade.exceptions import OperationalException
                from public_only import CCXT_KEYS
                from unittest.mock import patch
                self_test = self_outer
                self_test.assertTrue(self.native['sync_and_async_no_order_credentials'])
                for cfg in (config['exchange'], config['exchange'].get('ccxt_config', {}),
                            config['exchange'].get('ccxt_async_config', {})):
                    self_test.assertFalse(any(cfg.get(key) for key in CCXT_KEYS))
                wire_requests=[]
                client=SimpleNamespace(id='binance', fetch=lambda *a:wire_requests.append(a),
                                       apiKey=None,secret=None)
                with patch.object(Binance,'_init_ccxt',return_value=client), patch(
                    'startup_public_meter.original_bootstrap_client',side_effect=lambda item,_:item):
                    connected=object.__new__(C11PaperExchange)._init_ccxt(config['exchange'],True,{})
                self_test.assertIs(connected,client)
                connected.fetch('https://fapi.binance.com/fapi/v1/time')
                for url,method,headers in (
                    ('https://fapi.binance.com/fapi/v1/order','POST',None),
                    ('https://fapi.binance.com/fapi/v2/account','GET',None),
                    ('https://fapi.binance.com/fapi/v1/time','GET',{'X-MBX-APIKEY':'fixture-only'}),
                ):
                    with self_test.assertRaisesRegex(OperationalException,'PUBLIC_GET_ONLY'):
                        connected.fetch(url,method,headers)
                self_test.assertEqual(len(wire_requests),1)
                events.append(('native_config',config['dry_run'],config['dry_run_wallet'],
                               type(strategy).__name__,self.native['orders_submitted']))
            def run(self):
                events.append(('run',))
            def exit(self):
                pass
        wire=PolicyWire(rsp_r,req_w)
        def run(*,bad=False):
            seed=ScopedSeedFactory(review_catalog=Path('/opt/c11-reviewed-seeds'),
                review_pin=stage_pin.CATALOG_SHA,runtime_manifest_sha=stage_pin.RUNTIME_SHA,
                expected_manifest_sha=stage_pin.RUNTIME_SHA,isolated_test=True)
            proof=FreshDockerPaperOneShot(seed,expected,raw,release.sign(raw) if not bad else policy.sign(raw),
                                          rk,pk,backup,lambda:500,wire)
            run_locked(dict(wallet_usdt=1000,ledger=str(ledger),generation_floor=8,publication_binding=binding),
                (),lambda:PaperState(require_existing=True),verify_state_file,intake,startup_config,
                lambda root:object(),ProbeWorker,seed_scope=seed,one_shot=proof,
                history_startup=FactoryAdmission(stage_pin.RUNTIME_SHA))
        before=ledger.read_bytes()
        with self.assertRaises(Hold):
            run(bad=True)
        self.assertEqual((ledger.read_bytes(),calls,events),(before,[],[]))
        run()
        self.assertEqual(events,[('native_config',True,1000,'C11ManagedPaper',0),('run',)])
        self.assertEqual(calls,['C11_POLICY_PROBE_V1','C11_FRESH_POLICY_CONSUME_V1'])
        with self.assertRaisesRegex(Hold,'C11_FRESH_NATIVE_ALREADY_CONSUMED'):
            run()
        self.assertEqual(len(calls),2)
        self.assertEqual(ledger.read_bytes(),before)
        self.assertEqual(sha256(prior.read_bytes()).hexdigest(),old)
