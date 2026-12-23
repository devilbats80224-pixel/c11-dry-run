"""Exercise diagnostic-only scoping on the same packaged Python import."""
from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from entry_verdict_receipt import ACTIVE, mark_primary, publish

outside = [None]
mark_primary('NO_PRIMARY_SIGNAL')
assert outside == [None]
token = ACTIVE.set(outside)
try:
    mark_primary('RPD5_NOT_LONG_NONNEGATIVE')
    mark_primary('NATIVE_INPUT_UNAVAILABLE')
    assert outside == ['RPD5_NOT_LONG_NONNEGATIVE']
    mark_primary('producer text must not become a reason', force=True)
    assert outside == ['RPD5_NOT_LONG_NONNEGATIVE']
    mark_primary('CLOSED5_REJECTED_BREAK', force=True)
    assert outside == ['CLOSED5_REJECTED_BREAK']
finally:
    ACTIVE.reset(token)
assert ACTIVE.get() is None
out = io.StringIO()
with redirect_stdout(out):
    publish('牛来/USDT:USDT', 900_000, 'primary', outside[0])
    publish('ABC/USDT:USDT', 900_000, 'order', 'NATIVE_ORDER_SENT')
    publish('ABC/USDT:USDT', 900_001, 'primary', 'NO_PRIMARY_SIGNAL')
    publish('ABC/USDT:USDT', 900_000, 'primary', 'private value')
    publish('ABC/USDT:USDT', 900_000, 'order', 'NO_PRIMARY_SIGNAL')
    publish('local/file/USDT:USDT', 900_000, 'primary', 'NO_PRIMARY_SIGNAL')
a, b = map(json.loads, out.getvalue().splitlines())
assert a['symbol']=='牛来USDT' and a['reason']=='CLOSED5_REJECTED_BREAK'
assert b['symbol']=='ABCUSDT' and b['reason']=='NATIVE_ORDER_SENT' and b['phase']=='order'
assert set(a)=={'schema','symbol','end_ms','phase','reason','route','observed_ms'}
with patch('builtins.print', side_effect=OSError('ignored sink outage')):
    assert publish('ABC/USDT:USDT', 900_000, 'primary', 'NO_PRIMARY_SIGNAL') is None
print('C11_ENTRY_VERDICT_REASON_SCOPED_AND_PASSIVE')


class BoundOrderFactDetailTest(unittest.TestCase):
    def test_fixed_detail_is_first_denial_only_and_does_not_change_v1(self):
        import json
        import entry_verdict_receipt as receipt
        lines = []
        sink = receipt.DIAGNOSTIC_SINK.set(lines.append)
        state = [None, None]
        token = receipt.ORDER_FACT.set(state)
        try:
            base = 'ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE'
            self.assertIsNone(receipt.unavailable_order_fact(base, 'PRIMARY_CANDIDATE_MISSING'))
            self.assertIsNone(receipt.unavailable_order_fact(base, 'PRIMARY_RANK_UNVERIFIED'))
            receipt.publish('STBL/USDT:USDT', 900000, 'order', base)
            receipt.publish_order_detail('STBL/USDT:USDT', 900000, base, state[1], 'c11_primary')
            receipt.publish_order_detail('STBL/USDT:USDT', 900000, base, 'secret-like-free-text', 'c11_primary')
            first, detail = [json.loads(line) for line in lines]
            self.assertTrue(receipt.accepted_verdict_event(first))
            self.assertEqual(detail['detail'], 'PRIMARY_CANDIDATE_MISSING')
            self.assertEqual(set(detail), {'schema', 'symbol', 'end_ms', 'observed_ms', 'reason', 'detail'})
        finally:
            receipt.ORDER_FACT.reset(token)
            receipt.DIAGNOSTIC_SINK.reset(sink)

    def test_holding_fingerprints_are_bounded_private_and_require_matched_baseline(self):
        import entry_verdict_receipt as receipt
        observer = receipt.HoldingBindingDiagnostics()
        parts = [1, 'pair', 'order', 30, 2, 4.1, 3.5, 3.0, 0.001, 'episode']
        self.assertEqual(observer.detail('original', 'new', parts, None), 'HOLDING_COMPONENT_BASELINE_UNAVAILABLE')
        self.assertIsNone(observer.detail('original', 'original', parts, None))
        self.assertEqual(observer.detail('original', 'new', parts, 31), 'HOLDING_REPLAY_START_CHANGED')
        changed = parts.copy(); changed[6] = 2.5
        self.assertEqual(observer.detail('original', 'new', changed, None), 'HOLDING_PROTECTION_CHANGED')
        changed[4] = 3
        self.assertEqual(observer.detail('original', 'new', changed, None), 'HOLDING_MULTIPLE_GROUPS_CHANGED')
        for i in range(32):
            key = str(i)
            self.assertIsNone(observer.detail(key, key, parts, None))
        self.assertEqual(observer.detail('original', 'new', changed, None), 'HOLDING_COMPONENT_BASELINE_UNAVAILABLE')

    def test_exact_native_entry_gate_stale_absent_rank_expiry_and_positive(self):
        import ast
        from decimal import Decimal
        from pathlib import Path
        import sys
        from types import SimpleNamespace as N
        import entry_verdict_receipt as receipt
        class PrimaryExecutionReceipt:
            pass
        module = Path(receipt.__file__).resolve().parents[1] / 'c11_worker' / 'native_worker.py'
        method = next(n for n in ast.walk(ast.parse(module.read_bytes())) if
                      isinstance(n, ast.FunctionDef) and n.name == 'entry_inputs')
        scope = {'ADMISSION': receipt.ADMISSION,
                 'unavailable_order_fact': receipt.unavailable_order_fact, 'Decimal': Decimal}
        exec(compile(ast.Module(body=[method], type_ignores=[]), str(module), 'exec'), scope)
        pair = 'TEST/USDT:USDT'
        original = PrimaryExecutionReceipt(); original.pair = pair; original.end = 900000
        original.inputs = {'valid_until_ms': 990000, 'scope': N(symbol='TESTUSDT')}; original.clock = None
        good = dict(pair=pair, symbol='TESTUSDT', ratio=Decimal('.20'), expires_ns=11000000, generation=3)
        accepted = N(pair=pair)
        cases = (
            (990000, good, True, 'PRIMARY_RECEIPT_NOT_CURRENT'),
            (901000, None, True, 'PRIMARY_CANDIDATE_MISSING'),
            (901000, good, False, 'PRIMARY_RANK_UNVERIFIED'),
            (901000, good | {'symbol': 'FOREIGN'}, True, 'PRIMARY_CANDIDATE_BINDING_MISMATCH'),
            (901000, good | {'ratio': Decimal('.19')}, True, 'PRIMARY_RATIO_INVALID_OR_BELOW_THRESHOLD'),
            (901000, good | {'expires_ns': 1000000}, True, 'PRIMARY_CANDIDATE_LEASE_EXPIRED'),
            (901000, good, True, None),
        )
        with patch.dict(sys.modules, {'C11NativePaperCandidate': N(PrimaryExecutionReceipt=PrimaryExecutionReceipt)}):
            for ms, spec, ranked, reason in cases:
                with self.subTest(reason=reason):
                    trace = {'primary_receipt': original, 'pair': pair, 'end': original.end}
                    first = [None, None]
                    t = receipt.ADMISSION.set(trace); o = receipt.ORDER_FACT.set(first)
                    scope['time'] = N(time_ns=lambda: ms*1000000, monotonic_ns=lambda:1000000)
                    calls = []
                    bot = N(feed=N(candidate=lambda _:N(**spec) if spec is not None else None),
                            observed_ranked=lambda _:ranked,
                            policy=N(entry_facts=lambda *args: calls.append(args) or accepted))
                    try:
                        result = scope['entry_inputs'](bot, pair)
                        if reason:
                            self.assertEqual(result, (None, None))
                            self.assertEqual(first, ['ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE', reason])
                            self.assertEqual(calls, [])
                            self.assertNotIn('primary_receipt_accepted', trace)
                        else:
                            facts, inputs = result
                            self.assertIs(facts, accepted)
                            self.assertEqual(len(calls), 1)
                            self.assertEqual(first, [None, None])
                            self.assertTrue(trace['primary_receipt_accepted'])
                            self.assertEqual(original.inputs['valid_until_ms'], 990000)
                            self.assertEqual(inputs['valid_until_ms'], 901010)
                    finally:
                        receipt.ORDER_FACT.reset(o); receipt.ADMISSION.reset(t)

if __name__ == "__main__":
    unittest.main()
