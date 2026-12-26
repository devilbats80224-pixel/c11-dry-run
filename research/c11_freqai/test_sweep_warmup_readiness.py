import unittest
from dataclasses import replace
from pathlib import Path
import tempfile
import os
import sqlite3
import hashlib
from types import SimpleNamespace
from sweep_warmup_readiness import (QUARTER as Q, Scope, Quarter, WarmupArchive,
                                    assess, minimum_window, missing_minimum, NativeBinding, bind_native)

class WarmupTest(unittest.TestCase):
    def setUp(self):
        self.E=1000*Q
        self.scope=Scope("A","gen1",Q,self.E-2*Q,self.E,self.E+20_000)
        self.rows=[Quarter("A",i*Q,(i+1)*Q,None,"verified-source") for i in range(1,1000)]

    def test_old_deficit_and_hypothesis_are_not_receipt(self):
        archive=WarmupArchive(self.rows)
        start,end=minimum_window(self.scope)
        self.assertEqual(end,self.E)
        self.assertEqual(start,self.E-703*Q)
        self.assertEqual(len(missing_minimum(self.scope,archive,"actual")),703)
        self.assertEqual(missing_minimum(self.scope,archive,"historical"),())

    def test_add_return_dedup_and_revised_source(self):
        archive=WarmupArchive(self.rows)
        a=self.scope
        b=Scope("B","gen1",Q,a.onset,a.end,a.asof)
        ret=Scope("A","gen2",Q,a.onset,a.end,a.asof)
        self.assertEqual(missing_minimum(a,archive,"historical"),())
        self.assertEqual(missing_minimum(ret,archive,"historical"),())
        self.assertEqual(len(missing_minimum(b,archive,"historical")),703)
        with self.assertRaises(ValueError):
            WarmupArchive(self.rows+[Quarter("A",Q,2*Q,None,"different-source")])

    def test_future_gap_and_no_quarter(self):
        start,_=minimum_window(self.scope)
        rows=[Quarter("A",i*Q,(i+1)*Q,(i+1)*Q,"verified-source")
              for i in range(1,1000) if i*Q!=start]
        rows.append(Quarter("A",start,start+Q,self.scope.asof+1,"verified-source"))
        archive=WarmupArchive(rows)
        self.assertEqual(missing_minimum(self.scope,archive,"actual"),(start,))
        self.assertEqual(missing_minimum(self.scope,archive,"historical"),())
        with self.assertRaises(ValueError):
            minimum_window(Scope("A","g",Q,self.E+Q,self.E,self.E))
        self.assertIsNone(minimum_window(Scope("A","g",Q,self.E+1,self.E+Q-1,self.E+Q-1)))

    def bind(self, seed, deficit, mode="actual", *, foreign_db=False):
        folder=tempfile.TemporaryDirectory(dir=os.environ.get("C11_TEST_TMP"))
        self.addCleanup(folder.cleanup)
        path=Path(folder.name)/"evidence.sqlite"
        db=sqlite3.connect(path)
        db.execute("create table evidence(id integer)")
        db.commit()
        db.close()
        db=sqlite3.connect(f"file:{path}?mode=ro&immutable=1",uri=True)
        self.addCleanup(db.close)
        db.execute("pragma query_only=ON")
        store=SimpleNamespace(db=db if not foreign_db else None)
        proof=SimpleNamespace(symbol=self.scope.symbol,open_ms=Q,proven_at_ms=Q)
        store.contract_segment=lambda symbol,listing,asof: proof
        pin=hashlib.sha256(path.read_bytes()).hexdigest()
        engine=Path(__file__)
        b=NativeBinding(self.scope,mode,pin,hashlib.sha256(engine.read_bytes()).hexdigest(),
                        self.E,self.E+Q)
        reader=bind_native(b,source_path=path,engine_path=engine,store=store,proof=proof,
                           seed=lambda *args,**kw:seed(**kw),
                           deficit=lambda *args,**kw:deficit(**kw))
        return reader,b

    def test_minimum_not_convergence_and_original_deficit(self):
        def unknown(**kw):return (),None
        read,b=self.bind(unknown,lambda **_:(self.E-Q,self.E))
        self.assertEqual(assess(self.scope,read,expected=b).state,"unknown-gap")
        read,b=self.bind(unknown,lambda **_:None,"historical")
        self.assertEqual(assess(self.scope,read,expected=b).state,"unknown-convergence")
        start,end=minimum_window(self.scope)
        bars=tuple(SimpleNamespace(open_ms=t,received_ms=t+Q) for t in range(start,end,Q))
        read,b=self.bind(lambda **_:(bars,()),lambda **_:None)
        self.assertEqual(assess(self.scope,read,expected=b).state,"actual-bound-caller-evidence")
        read,b=self.bind(lambda **_:(bars,(self.E,)),lambda **_:None,"historical")
        self.assertEqual(assess(self.scope,read,expected=b).state,"historical-hypothesis-verified")
        read,b=self.bind(lambda **_:(bars[1:],()),lambda **_:None)
        with self.assertRaises(ValueError):
            assess(self.scope,read,expected=b)
        late=bars[:-1]+(SimpleNamespace(open_ms=end-Q,received_ms=self.scope.asof+1),)
        read,b=self.bind(lambda **_:(late,()),lambda **_:None)
        with self.assertRaises(ValueError):
            assess(self.scope,read,expected=b)

    def test_foreign_rows_duplicate_events_and_malformed_deficit(self):
        start,end=minimum_window(self.scope)
        bars=tuple(SimpleNamespace(open_ms=t,received_ms=t+Q,symbol="B") for t in range(start,end,Q))
        read,b=self.bind(lambda **_:(bars,()),lambda **_:None)
        with self.assertRaises(ValueError):
            assess(self.scope,read,expected=b)
        right=tuple(SimpleNamespace(open_ms=t,received_ms=t+Q,symbol="A") for t in range(start,end,Q))
        for events in ((self.E,self.E),(self.E,self.E-Q),(True,), (0,)):
            read,b=self.bind(lambda **_:(right,events),lambda **_:None)
            with self.assertRaises(ValueError):
                assess(self.scope,read,expected=b)
        for deficit in ((-Q,0),(Q,Q),(Q,2*Q),(False,Q)):
            read,b=self.bind(lambda **_:((),None),lambda **_:deficit)
            with self.assertRaises(ValueError):
                assess(self.scope,read,expected=b)
        # Same shape but foreign source, generation, mode, clock, expiry.
        read,b=self.bind(lambda **_:(right,()),lambda **_:None)
        for bad in (replace(b,mode="historical"),replace(b,source_sha256="0"*64),
                    replace(b,engine_sha256="0"*64),
                    replace(b,scope=replace(self.scope,generation="gen2")),
                    replace(b,scope=replace(self.scope,asof=self.scope.asof+1)),
                    replace(b,roster_expiry_ms=self.E)):
            with self.assertRaises(ValueError):
                assess(self.scope,read,expected=bad)
        with self.assertRaises(ValueError):
            self.bind(lambda **_:(right,()),lambda **_:None,foreign_db=True)
