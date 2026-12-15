from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
import sqlite3
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from release_regressions import launcher_policy_relay as relay
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from independent_release_review import digest


class FreshBroker(TestCase):
    def test_current_purpose_then_atomic_consumption(self):
        with TemporaryDirectory() as root:
            db=Path(root)/'nonce.db'
            with sqlite3.connect(db) as conn:
                conn.execute('CREATE TABLE spent_fresh_epoch (nonce TEXT PRIMARY KEY, ticket TEXT NOT NULL, volume TEXT NOT NULL UNIQUE, scope TEXT NOT NULL)')
            scope={'new_volume_identity':'a'*64}
            pinned={'scope':scope,'owner_nonce':'b'*64,'policy_revision':2}
            policy={'state':'active','schema':'C11_PAPER_FRESH_EPOCH_OWNER_INTENT_V1',
                    'operation':'paper_only_fresh_epoch','policy_revision':2,'owner_nonce':'b'*64,
                    'starts_ms':100,'expires_ms':500,'scope_digest':digest(scope),'review_digest':'d'*64}
            pinned['policy_digest']=digest(policy)
            receipt=relay.frame({'schema':'C11_PAPER_FRESH_EPOCH_RELEASE_V1',
                'operation':'paper_only_fresh_epoch','issued_ms':100,'expires_ms':500,
                'owner_nonce':'b'*64,'scope_digest':digest(scope)})[:-1]
            signature=b'fixture-only'
            def new_broker():
                return relay.bind_verified_fresh_epoch_broker(receipt,signature,
                expected=pinned,read_policy=lambda:dict(policy),
                verify_ticket=lambda r,s,e,t:r==receipt and s==signature and e==pinned and t==200,
                sign_policy=lambda raw:sha256(raw).digest(),now_ms=lambda:200,
                open_registry=lambda:sqlite3.connect(db,isolation_level=None))
            responder=new_broker()
            ticket=sha256(receipt).hexdigest()
            with self.assertRaises(PermissionError):
                responder.consume('f'*64,ticket,'b'*64,'a'*64,digest(scope))
            status,_=responder('e'*64,ticket)
            self.assertEqual(json.loads(status)['operation'],'paper_only_fresh_epoch')
            policy['state']='revoked'
            with self.assertRaises(PermissionError):
                responder.consume('e'*64,ticket,'b'*64,'a'*64,digest(scope))
            policy['state']='active'
            # Real protected connection and kernel peer identity, no injected peer.
            if sys.platform=='darwin':
                server,client=socket.socketpair()
                with server,client,ThreadPoolExecutor(max_workers=1) as pool:
                    served=pool.submit(responder.serve,server,allowed_uid=os.getuid())
                    client.settimeout(2)
                    client.sendall(relay.frame(dict(schema='C11_POLICY_PROBE_V1',challenge='8'*64,
                                                     receipt_sha256=ticket)))
                    observed=json.loads(client.makefile('rb').readline())
                    self.assertEqual(json.loads(bytes.fromhex(observed['status']))['challenge'],'8'*64)
                    served.result(3)
            status,_=responder('c'*64,ticket)
            self.assertEqual(json.loads(status)['challenge'],'c'*64)
            alternate=new_broker()
            alternate('d'*64,ticket)
            def consume(broker, challenge):
                req_read, req_write=os.pipe()
                rsp_read, rsp_write=os.pipe()
                try:
                    os.write(req_write,relay.frame(dict(schema='C11_FRESH_POLICY_CONSUME_V1',
                        challenge=challenge,receipt_sha256=ticket,owner_nonce='b'*64,
                        volume_identity='a'*64,scope_digest=digest(scope))))
                    relay.relay_fresh_policy_exchange(req_read,rsp_write,broker)
                    answer=json.loads(os.read(rsp_read,4096))
                    self.assertEqual(answer['schema'],'C11_FRESH_POLICY_CONSUME_REPLY_V1')
                    self.assertEqual(json.loads(bytes.fromhex(answer['status']))['challenge'],challenge)
                    return True
                except PermissionError:
                    return False
                finally:
                    for fd in (req_read,req_write,rsp_read,rsp_write):
                        os.close(fd)
            with ThreadPoolExecutor(max_workers=2) as pool:
                left=pool.submit(consume,responder,'c'*64)
                right=pool.submit(consume,alternate,'d'*64)
                self.assertEqual(sorted((left.result(),right.result())),[False,True])
            with self.assertRaises(PermissionError):
                responder('9'*64,ticket)
            with sqlite3.connect(db) as conn:
                self.assertEqual(conn.execute('SELECT nonce,ticket,volume,scope FROM spent_fresh_epoch').fetchall(),
                                 [('b'*64,ticket,'a'*64,digest(scope))])
