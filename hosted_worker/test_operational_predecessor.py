import hashlib,json,unittest,os,tempfile
from operational_predecessor import accept, Refused, PURPOSE, _claim_once, native_pending

class Proof(unittest.TestCase):
    def setUp(self):
        self.scope=dict(installation='a'*32, epoch='b'*32, predecessor='c'*64,
                        old_image='sha256:'+'1'*64, new_image='sha256:'+'2'*64,
                        volume=[1,2],ledger=[1,3],writer=[1,4],archive=[1,5],
                        backup_sha='3'*64, held_sha='4'*64, rollback_sha='5'*64)
        self.row=dict(self.scope,purpose=PURPOSE,sequence=3,issued_ms=10,expires_ms=20)
        self.state=dict(self.scope,holders=0,pending_orders=0,pending_intents=0,
                        unknown_intents=0,held_count=1)
    def run_case(self,row=None,state=None,**overrides):
        blob=json.dumps(self.row if row is None else row).encode()
        args=dict(authenticated_sha=hashlib.sha256(blob).hexdigest(),expected=self.scope,
                  readback=self.state if state is None else state,writer_fence_held=True,
                  sequence_floor=2,now_ms=11)
        return accept(blob,**(args|overrides))
    def test_admit(self):
        self.assertEqual(self.run_case(),3)
    def test_binding_and_ledger_drift(self):
        for key in self.scope:
            with self.subTest(key=key),self.assertRaises(Refused):
                self.run_case(row=self.row|{key:'wrong'})
            with self.subTest(readback=key),self.assertRaises(Refused):
                self.run_case(state=self.state|{key:'wrong'})
    def test_busy_replay_expiry_forgery_and_no_fence(self):
        for key in ('holders','pending_orders','pending_intents','unknown_intents'):
            with self.subTest(key=key),self.assertRaises(Refused):
                self.run_case(state=self.state|{key:1})
        for args in ({'authenticated_sha':'0'*64},{'sequence_floor':3},{'now_ms':20},{'writer_fence_held':False}):
            with self.subTest(args=args),self.assertRaises(Refused):
                self.run_case(**args)
        with self.assertRaises(Refused): self.run_case(state=self.state|{'held_count':0})

    def test_durable_idempotency_bound_to_epoch_and_sequence(self):
        with tempfile.TemporaryDirectory() as target:
            fd=os.open(target,os.O_RDONLY|os.O_DIRECTORY)
            try:
                key='6'*64
                _claim_once(fd, owner=os.getuid(), epoch=self.scope['epoch'], sequence=3, receipt_sha=key)
                for supplied in (key,'7'*64):
                    with self.assertRaises(Refused):
                        _claim_once(fd,owner=os.getuid(),epoch=self.scope['epoch'],sequence=3,receipt_sha=supplied)
                os.chmod(target,0o755)
                with self.assertRaises(Refused):
                    _claim_once(fd,owner=os.getuid(),epoch=self.scope['epoch'],sequence=4,receipt_sha=key)
            finally: os.close(fd)

    def test_native_pending_readback(self):
        import sqlite3
        with sqlite3.connect(':memory:') as db, sqlite3.connect(':memory:') as journal:
            db.executescript('CREATE TABLE trades(is_open); CREATE TABLE orders(ft_is_open); INSERT INTO trades VALUES(1);')
            journal.executescript("""
                CREATE TABLE intents(kind,ref);
                CREATE TABLE c11_paper_buy_precommit(reference);
                CREATE TABLE c11_route_exit(ref);
                INSERT INTO intents VALUES('entry','proved');
            """)
            self.assertEqual(native_pending(db,journal),
                  dict(held_count=1,pending_orders=0,pending_intents=0,unknown_intents=0))
            db.execute('INSERT INTO orders VALUES (1)')
            journal.executescript("""
                INSERT INTO intents VALUES('trim',NULL),('unknown','proved');
                INSERT INTO c11_paper_buy_precommit VALUES('pending');
                INSERT INTO c11_route_exit VALUES(NULL);
            """)
            self.assertEqual(native_pending(db,journal),
                  dict(held_count=1,pending_orders=1,pending_intents=3,unknown_intents=1))
            journal.execute('DROP TABLE c11_route_exit')
            with self.assertRaises(Refused): native_pending(db,journal)

if __name__=='__main__': unittest.main()
