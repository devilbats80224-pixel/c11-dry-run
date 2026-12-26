"""Execute original native method and offline research adapter with controlled store."""
import ast
import math
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT=Path(__file__).resolve().parents[2]/'hosted_worker/source/c11_worker'
FIVE=300000;QUARTER=900000

def extract(path,names,scope):
    tree=ast.parse(path.read_text())
    nodes=[n for n in tree.body if isinstance(n,(ast.ClassDef,ast.FunctionDef)) and n.name in names]
    if len(nodes)!=len(names):raise AssertionError("native source function missing")
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),'exec'),scope)

NS=dict(dataclass=dataclass,math=math,FIVE=FIVE,QUARTER=QUARTER)
extract(ROOT/'causal_bars.py',{'ClosedBar'},NS)
Bar=NS['ClosedBar']

class Store:
    def __init__(self,origin,end):
        self.origin=origin;self.end=end;self.direct={};self.projected={};self.db=self
        self.proof=SimpleNamespace(symbol='A',open_ms=origin,proven_at_ms=origin)
        self.retained=True;self.bad_binding=False
    def segment(self,s):return self.proof if s=='A' else None
    def execute(self,sql,args=()):
        if 'sqlite_master' in sql:return self if self.retained else Empty()
        if self.bad_binding or args[0]!='A':return Empty()
        return Listing()
    def fetchone(self):return (1,)
    def contract_segment(self,s,l,a):return self.proof if self.retained and s=='A' and l==FIVE else None
    def listing_range(self,s,w,start,end,a):
        return self.range(s,w,start,end,a)
    def range(self,s,w,start,end,a):
        if s!='A':return ()
        rows=tuple(self.direct[t] for t in range(start,end,FIVE) if t in self.direct)
        return rows if len(rows)==(end-start)//FIVE and all(b.received_ms<=a for b in rows) else ()

class Empty:
    def fetchone(self):return None

class Listing:
    def fetchone(self):return (FIVE,)

def project(store,s,w,start,end,a):
    if s!='A':return None
    rows=tuple(store.projected[t] for t in range(start,end,FIVE) if t in store.projected)
    return rows if len(rows)==(end-start)//FIVE and all(b.received_ms<=a for b in rows) else None

NS['project_closed_minutes']=project
extract(ROOT/'live_signal_evidence.py',{'read_seeded'},NS)
extract(Path(__file__).with_name('mixed_seeded_signal_prices.py'),{'SeededSignalPrice','read_seeded_signal_prices'},NS)
old=NS['read_seeded'];new=NS['read_seeded_signal_prices']

class MixedTests(unittest.TestCase):
    def setUp(self):
        self.o=3*FIVE;self.e=self.o+260*FIVE;self.a=self.e+20000
        self.s=Store(self.o,self.e)
        self.times=list(range(self.o,self.e,FIVE))
        self.b=lambda t,quote=100.:Bar(t,t+FIVE,10.,11.,9.,10.5,5.,quote)
    def new(self,s='A'):return new(self.s,s,self.o,self.e,self.a)
    def test_actual_shape_red_green(self):
        self.s.projected={t:self.b(t) for t in self.times[:-1]}
        self.s.direct={t:self.b(t,100.00000000000001) for t in self.times[-2:]}
        self.assertEqual(old(self.s,'A',self.o,FIVE,self.e,self.a),())
        result=self.new();self.assertEqual(len(result),260)
        self.assertEqual(result[-1].direct_received_ms,self.e)
        self.assertIsNone(result[-1].projected_received_ms)
        self.assertIsNotNone(result[-2].direct_received_ms)
        self.assertIsNotNone(result[-2].projected_received_ms)
        self.assertFalse(hasattr(result[-2],'quote'));self.assertFalse(hasattr(result[-2],'volume'))
        self.assertEqual([x.open_ms for x in result],self.times)
        self.assertEqual(self.new('B'),())
    def test_direct_and_projected_old_route(self):
        self.s.direct={t:self.b(t) for t in self.times}
        self.assertEqual(len(self.new()),260)
        self.s.direct={};self.s.projected={t:self.b(t) for t in self.times}
        self.assertEqual(len(self.new()),260)
        self.s.retained=False
        self.assertEqual(self.new(),())
    def test_scope_gap_late_conflict(self):
        self.s.projected={t:self.b(t) for t in self.times[:-1]}
        self.assertEqual(self.new(),())
        t=self.times[-1]
        self.s.direct[t]=Bar(t,self.a+1,10,11,9,10.5,5,100)
        self.assertEqual(self.new(),())
        self.s.direct[t]=self.b(t)
        self.s.projected[t]=Bar(t,t+FIVE,10,11,9,10.6,5,100)
        self.assertEqual(self.new(),())
        self.s.projected[t]=Bar(t,t+FIVE,10,11,9,10.5,6,100)
        self.assertEqual(self.new(),())
        self.s.projected[t]=self.b(t)
        self.s.bad_binding=True
        self.assertEqual(self.new(),())
    def test_scope_of_opt_in(self):
        a=(ROOT/'live_signal_evidence.py').read_text()
        b=(ROOT/'nw5_entry.py').read_text()
        for production in (a,b):
            self.assertNotIn('read_seeded_signal_prices',production)
            self.assertNotIn('mixed_seeded_signal_prices',production)
        self.assertIn('r5=read_seeded(store,symbol,origin.open_ms,FIVE,end,as_of)',a)
        self.assertIn('rows=read_seeded(store,symbol,proof.open_ms,FIVE,end,now)',b)
        self.assertIn('needed=store.range(symbol,FIVE,last15-6*FIVE,last15,as_of)',a)
        self.assertIn('quote=dict(previous=float(sum(r.quote for r in needed[:3]))',a)
    def test_duplicate_and_wrong_clock(self):
        self.s.projected={t:self.b(t) for t in self.times[:-1]}
        self.s.direct[self.times[-1]]=self.b(self.times[-1])
        original=self.s.range
        self.s.range=lambda s,w,start,end,a:(self.b(start),self.b(start)) if end-start==FIVE else original(s,w,start,end,a)
        self.assertEqual(self.new(),())
        self.s.range=lambda s,w,start,end,a:(self.b(start-FIVE),) if end-start==FIVE else original(s,w,start,end,a)
        self.assertEqual(self.new(),())
if __name__=='__main__':unittest.main()
