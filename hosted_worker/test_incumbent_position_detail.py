"""Exact existing position-state first-false diagnostics; no orders or ledger."""
from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace as N
import ast
import unittest
from unittest.mock import patch
import sys

ROOT=Path(__file__).resolve().parent
PACKAGED=Path('/opt/c11_worker/runtime_facts.py').is_file()
if PACKAGED:
    import runtime_facts as actual
    assert Path(actual.__file__).resolve()==Path('/opt/c11_worker/runtime_facts.py')
    from entry_verdict_receipt import ORDER_FACT,unavailable_order_fact,accepted_order_detail_event
else:
    sys.path.insert(0,str(ROOT/'source/c11_owned_modules'))
    from entry_verdict_receipt import ORDER_FACT,unavailable_order_fact,accepted_order_detail_event


def position_fixture():
    if PACKAGED:return actual,actual.NativeEvidence.position_state
    source=ROOT/'source/c11_worker/runtime_facts.py'
    tree=ast.parse(source.read_text());cls=next(c for c in tree.body if isinstance(c,ast.ClassDef) and c.name=='NativeEvidence')
    functions=[f for f in cls.body if isinstance(f,ast.FunctionDef) and f.name in ('position_state','_early')]
    top=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('incumbent_unavailable','_early_unavailable')
         or isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_INCUMBENT_REPLAY' for t in n.targets)]
    ns={'MINUTE':60_000,'HOUR':3_600_000,'unavailable_order_fact':unavailable_order_fact,'ContextVar':ContextVar}
    exec(compile(ast.Module(body=top+functions,type_ignores=[]),str(source),'exec'),ns)
    return ns,ns['position_state']

class IncumbentDetails(unittest.TestCase):
    def test_existing_native_false_conditions_first_allowed_detail(self):
        _,fn=position_fixture()
        for native,campaign,early,detail in ((False,None,None,'INCUMBENT_NOT_NATIVE_PAPER'),
                (True,None,None,'INCUMBENT_CAMPAIGN_ENTRY_UNBOUND'),
                (True,(1000,2),None,'INCUMBENT_EARLY_REPLAY_UNAVAILABLE')):
            obj=N(campaign_entry=lambda t:campaign,_early=lambda *a:early)
            bot=N(native_paper_exchange=lambda:native);trade=N(amount=2)
            state=[None,None];token=ORDER_FACT.set(state)
            try: self.assertIsNone(fn(obj,bot,trade,61_000))
            finally:ORDER_FACT.reset(token)
            self.assertEqual(state,['ENTRY_FACTS_INCUMBENT_UNAVAILABLE',detail])
            self.assertTrue(accepted_order_detail_event(dict(schema='c11-entry-order-detail-v1',symbol='FIXTUREUSDT',
                end_ms=900_000,observed_ms=900_001,reason=state[0],detail=state[1])))

    def test_exact_holding_first_false_and_successful_unchanged_position(self):
        from contextlib import ExitStack
        module,fn=position_fixture()
        class Basis:pass
        class Facts:
            def __init__(self,*args):self.args=args
            def valid(self):return True
        end=1_000_000;entered=1000
        def run(change=None,prior=None,override=None):
            state=N(pending=False,held=True,last_E=end,entry=100.,hard_stop=90.,passed_stage=92.)
            atr=N(pending=False,last_E=end,published=93.,guard=N(loss=N(author_armed=True)))
            held=N(blocked=False,queue=lambda:(),old=state,atr=atr);basis=Basis()
            basis.trade_id=1;basis.pair='FIXTURE/USDT:USDT';basis.entry_ms=entered;basis.active=end;basis.state=held;basis.previous_close=95.
            trade=N(id=1,pair=basis.pair,amount=2,open_rate=100.,initial_stop_loss=90.,funding_fees=0.)
            obj=N(campaign_entry=lambda t:(entered,2));bot=N(native_paper_exchange=lambda:True,archived_routes=N(evidence=N(exit=lambda *_:basis)))
            if change:change(held,state,atr,basis,bot)
            values={'owned_priority':lambda *_:'NATIVE_HARD_CHECK_ONLY','wall_ms':lambda:end+5,'CausalExitBasis':Basis,'PositionFacts':Facts}
            values.update(override or {})
            with ExitStack() as stack:
                if isinstance(module,dict):stack.enter_context(patch.dict(module,values))
                else:
                    for k,v in values.items():stack.enter_context(patch.object(module,k,v))
                diag=prior or [None,None];token=ORDER_FACT.set(diag)
                try:result=fn(obj,bot,trade,end)
                finally:ORDER_FACT.reset(token)
            return result,diag
        changes=[(lambda h,s,a,b,bot:setattr(h,'blocked',True),'INCUMBENT_HOLDING_BLOCKED'),
                 (lambda h,s,a,b,bot:setattr(h,'queue',lambda:[1]),'INCUMBENT_HOLDING_QUEUE_PENDING'),
                 (lambda h,s,a,b,bot:setattr(s,'pending',True),'INCUMBENT_HOLDING_STATE_PENDING'),
                 (lambda h,s,a,b,bot:setattr(a,'pending',True),'INCUMBENT_HOLDING_ATR_PENDING'),
                 (lambda h,s,a,b,bot:setattr(s,'held',False),'INCUMBENT_HOLDING_NOT_HELD'),
                 (lambda h,s,a,b,bot:setattr(a,'last_E',end-1),'INCUMBENT_HOLDING_CLOSE_MISMATCH'),
                 (lambda h,s,a,b,bot:setattr(s,'entry',99.),'INCUMBENT_HOLDING_ENTRY_MISMATCH'),
                 (lambda h,s,a,b,bot:setattr(s,'hard_stop',89.),'INCUMBENT_HOLDING_STOP_MISMATCH'),
                 (lambda h,s,a,b,bot:setattr(b,'active',end-1),'INCUMBENT_CURRENT_EXIT_BASIS_MISMATCH'),
                 (lambda h,s,a,b,bot:setattr(bot.archived_routes.evidence,'exit',lambda *_:None),'INCUMBENT_CURRENT_EXIT_BASIS_UNAVAILABLE')]
        for change,detail in changes:
            with self.subTest(detail=detail):
                result,diag=run(change);self.assertIsNone(result);self.assertEqual(diag,['ENTRY_FACTS_INCUMBENT_UNAVAILABLE',detail])
        success,diag=run();self.assertEqual(success.args,('FIXTURE/USDT:USDT',2,100.,95.,90.,92.,93.,True,0.));self.assertEqual(diag,[None,None])
        result,diag=run(lambda h,s,a,b,bot:setattr(b,'previous_close',None));self.assertIsNone(result)
        self.assertEqual(diag,['ENTRY_FACTS_INCUMBENT_CURRENT_MARK_UNAVAILABLE',None])
        result,diag=run(changes[0][0],['ENTRY_FACTS_CLOCK_UNAVAILABLE',None]);self.assertIsNone(result)
        self.assertEqual(diag,['ENTRY_FACTS_CLOCK_UNAVAILABLE',None])
        result,diag=run(override={'owned_priority':lambda *_:'OTHER'});self.assertIsNone(result)
        self.assertEqual(diag,['ENTRY_FACTS_INCUMBENT_UNAVAILABLE','INCUMBENT_NATIVE_PRIORITY_NOT_READY'])
        class SizingReader:
            def entry_sizing(self,*a):return None
        sizing={'wall_ms':lambda:end+60_000,'PaperSizingRouteEvidence':SizingReader}
        result,diag=run(override=sizing);self.assertIsNone(result)
        self.assertEqual(diag,['ENTRY_FACTS_INCUMBENT_UNAVAILABLE','INCUMBENT_SIZING_READER_UNAVAILABLE'])
        result,diag=run(lambda h,s,a,b,bot:setattr(bot.archived_routes,'evidence',SizingReader()),override=sizing);self.assertIsNone(result)
        self.assertEqual(diag,['ENTRY_FACTS_INCUMBENT_UNAVAILABLE','INCUMBENT_PRIOR_SIZING_EVIDENCE_UNAVAILABLE'])

    def test_shared_early_exit_route_does_not_emit_incumbent_detail(self):
        module,fn=position_fixture();early=module['_early'] if isinstance(module,dict) else module.NativeEvidence._early
        entered=1000;end=61_000
        obj=N(campaign_entry=lambda _: (entered,2),risk_replay_start=lambda *_:end)
        obj._early=lambda *args:early(obj,*args)
        bot=N(native_paper_exchange=lambda:True);trade=N(amount=2)
        diag=[None,None];token=ORDER_FACT.set(diag)
        try:
            self.assertIsNone(early(obj,bot,trade,end,(entered,2)));self.assertEqual(diag,[None,None])
            self.assertIsNone(fn(obj,bot,trade,end));self.assertEqual(diag,['ENTRY_FACTS_INCUMBENT_UNAVAILABLE','INCUMBENT_EARLY_REPLAY_WINDOW'])
            self.assertFalse((module['_INCUMBENT_REPLAY'] if isinstance(module,dict) else module._INCUMBENT_REPLAY).get())
        finally:ORDER_FACT.reset(token)

if __name__=='__main__':unittest.main()
