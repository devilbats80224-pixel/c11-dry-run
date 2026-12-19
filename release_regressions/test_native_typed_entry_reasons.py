"""Exercise exact native routines without loading an exchange or ledger."""
import ast
from contextvars import ContextVar
from decimal import Decimal
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

SOURCE=Path(__file__).resolve().parents[1]/"hosted_worker"/"source"/"c11_worker"


class NativeEntryReasons(TestCase):
    def test_entry_input_recheck_preserves_original_scope_and_gate_results(self):
        method=next(n for n in ast.walk(ast.parse((SOURCE/"native_worker.py").read_text()))
                    if isinstance(n,ast.FunctionDef) and n.name=="entry_inputs")
        reasons=[]; trace=ContextVar("trace",default=None)
        close=1_800_000; pair="TEST/USDT:USDT"; symbol="TESTUSDT"
        class PrimaryExecutionReceipt(SimpleNamespace):
            pass
        stub=ModuleType("C11NativePaperCandidate")
        stub.PrimaryExecutionReceipt=PrimaryExecutionReceipt
        time=SimpleNamespace(time_ns=lambda:now*1_000_000,monotonic_ns=lambda:100_000_000)
        g=dict(ADMISSION=trace,time=time,Decimal=Decimal,unavailable_order_fact=reasons.append)
        exec(compile(ast.Module(body=[method],type_ignores=[]),str(SOURCE/"native_worker.py"),"exec"),g)
        for case,reason in [
            ("direct","INPUT_MISSING"),("receipt","RECEIPT_SCOPE_MISMATCH"),
            ("window","WINDOW_EXPIRED"),("old_close","CLOSE_NOT_CURRENT"),
            ("missing","CANDIDATE_MISSING"),("unranked","CANDIDATE_NOT_RANKED"),
            ("identity","CANDIDATE_IDENTITY_MISMATCH"),("type","OI_INVALID"),
            ("nan","OI_INVALID"),("threshold","OI_THRESHOLD"),
            ("lease","CANDIDATE_LEASE_EXPIRED"),("positive",None)]:
            with self.subTest(case=case),patch.dict(sys.modules,{"C11NativePaperCandidate":stub}):
                now=close+10 if case!="old_close" else close+900_002
                deadline=close+10 if case=="window" else close+910_000
                receipt=PrimaryExecutionReceipt(pair=pair,end=close,clock=None,
                    inputs={"valid_until_ms":deadline,"scope":SimpleNamespace(symbol=symbol)})
                cand=SimpleNamespace(pair=pair,symbol=symbol if case!="identity" else "OTHERUSDT",
                    ratio={"type":".20","nan":Decimal("NaN"),"threshold":Decimal(".1999")}.get(case,Decimal(".20")),
                    expires_ns=(100 if case=="lease" else 300)*1_000_000,generation=5)
                c=None if case=="missing" else cand
                obj=SimpleNamespace(primary_inputs=lambda _:None,policy=SimpleNamespace(entry_facts=lambda *_:"FACTS"),
                    feed=SimpleNamespace(candidate=lambda _:c),observed_ranked=lambda _:case!="unranked")
                info=None if case=="direct" else {"pair":pair,"end":close,
                    "primary_receipt":receipt if case!="receipt" else object()}
                token=trace.set(info)
                try:
                    reasons.clear()
                    actual=g["entry_inputs"](obj,pair)
                finally: trace.reset(token)
                if reason:
                    self.assertEqual(actual,(None,None))
                    self.assertEqual(reasons,["ENTRY_FACTS_PRIMARY_"+reason])
                else:
                    self.assertEqual(actual[0],"FACTS")
                    self.assertEqual(actual[1]["valid_until_ms"],now+200)
                    self.assertEqual(obj._entry_generation,(pair,5))
                    self.assertTrue(info["primary_receipt_accepted"])
                    self.assertFalse(reasons)

    def test_terminal_false_native_order_logging_only_describes_confirmed_witness_stage(self):
        tree=ast.parse((SOURCE/"ports"/"c11_native_paper_runner.py").read_text())
        method=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="execute_entry")
        outcome=next(n for n in ast.walk(method) if isinstance(n,ast.If)
                     and n.body and isinstance(n.body[0],ast.Assign)
                     and isinstance(n.body[0].targets[0],ast.Name) and n.body[0].targets[0].id=="outcome")
        stmt=compile(ast.Module(body=[outcome],type_ignores=[]),"<native-terminal>","exec")
        for ok,guard,expected in ((True,None,"NATIVE_ORDER_SENT"),(False,None,"NATIVE_ORDER_NOT_ACCEPTED"),
                                  (False,dict(started=False,completed=False),"NATIVE_ORDER_DECLINED_BEFORE_EXECUTION"),
                                  (False,dict(started=True,completed=False),"NATIVE_ORDER_EXECUTION_UNCONFIRMED"),
                                  (False,dict(started=True,completed=True),"NATIVE_ORDER_EXECUTION_UNACKNOWLEDGED")):
            env={"ok":ok,"guard":guard}
            exec(stmt,env)
            self.assertEqual(env["outcome"],expected)
            self.assertEqual(env["ok"],ok)
