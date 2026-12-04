"""Checker controls only. Synthetic diagnostics do not prove a native run."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from c11_profit_acceptance import MINUTE, WINDOWS, compare_window, strings, totals


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.a, self.b = WINDOWS['NOV']
        self.ref = [dict(symbol='TESTUSDT', entry_E=self.a, sequence=0,
                         event='ENTRY', bar_E=self.a, execution_clock_proxy=self.a, reason='ENTRY',
                         quantity='10', price='10', margin='20', fees='0.05', funding='0', realized=None),
                    dict(symbol='TESTUSDT', entry_E=self.a, sequence=1,
                         event='EXIT', bar_E=self.a+MINUTE, execution_clock_proxy=self.a+MINUTE, reason='EXAMPLE',
                         quantity='10', price='10.5', margin=None, fees='0.0525', funding='-0.1', realized='4.7975')]
        self.done = dict(realized='4.7975', terminal={})
        events = [dict(r, clock_basis='INDEPENDENT_ARCHIVED_MARKET_PROXY') for r in self.ref]
        self.native = dict(scope='NATIVE_ISOLATED_PAPER_EXECUTION', window=[self.a,self.b],
                           minute_clocks=(self.b-self.a)//MINUTE, first_clock=self.a, last_clock=self.b-MINUTE,
                           daily_resets=0, wallet_count=1, reference_results_used_as_input=False,
                           image_id='sha256:'+'f'*64, ledger_sha256='1'*64, unresolved_required_inputs=[],
                           ledger_readback_complete=True, events=events,
                           ledger_totals=strings(totals(events)), terminal_positions={})

    def compare(self, actual, **kwargs):
        return compare_window('NOV',self.ref,self.done,actual,**kwargs)

    def test_full_matching_clocked_economics(self):
        self.assertEqual(self.compare(self.native)['status'],'MATCHED_ARCHIVED_MODEL_LEDGER')

    def test_fast_snapshot_marks_unknown_without_candidate_trace(self):
        row=self.compare(self.native)['snapshots']['candidate']
        self.assertEqual(row['entries'],1)
        self.assertEqual(row['closed_positions'],1)
        self.assertEqual(row['realized_profit'],'4.7975')
        self.assertIsNone(row['candidate_count'])
        self.assertIsNone(row['strategy_rejected'])
        self.assertIsNone(row['pending_orders'])

    def test_snapshot_distinguishes_rejection_from_not_evaluated(self):
        rows=[dict(symbol='TESTUSDT',bar_E=self.a,outcome='ACCEPTED',reason='ORIGINAL_ENTRY'),
              dict(symbol='AUSDT',bar_E=self.a,outcome='STRATEGY_REJECTED',reason='RPD_DENIED'),
              dict(symbol='BUSDT',bar_E=self.a,outcome='NOT_EVALUATED',reason='DATA_MISSING'),
              dict(symbol='CUSDT',bar_E=self.a,outcome='NO_SIGNAL',reason='NO_PRIMARY')]
        expected={(x['symbol'],x['bar_E']) for x in rows}
        r=self.compare(dict(self.native,candidate_decisions=rows),expected_decision_keys=expected)
        x=r['snapshots']['candidate']
        self.assertEqual(x['candidate_count'],4)
        self.assertEqual(x['evaluated'],3)
        self.assertEqual(x['not_evaluated_reasons'],{'DATA_MISSING':1})
        self.assertEqual(x['strategy_reject_reasons'],{'RPD_DENIED':1})
        for invalid in (rows[:-1], rows+rows[:1]):
            dupe=self.compare(dict(self.native,candidate_decisions=invalid),expected_decision_keys=expected)
            self.assertIsNone(dupe['snapshots']['candidate']['candidate_count'])
            self.assertEqual(dupe['snapshots']['candidate']['decision_evidence'],'INVALID')
        dupe=self.compare(dict(self.native,candidate_decisions=rows+[
            dict(symbol='EXTRA',bar_E=self.a,outcome='NO_SIGNAL',reason='NO_PRIMARY')]),
            expected_decision_keys=expected)
        self.assertIsNone(dupe['snapshots']['candidate']['candidate_count'])
        self.assertEqual(dupe['snapshots']['candidate']['decision_evidence'],'INVALID')
        self.assertIsNone(self.compare(None)['snapshots']['candidate'])

    def test_partial_or_wrong_scope_never_prints_candidate_profit(self):
        for changes in [dict(window=[self.a,self.a+MINUTE]), dict(daily_resets=15),
                        dict(wallet_count=8), dict(unresolved_required_inputs=['MISSING_SOURCE']),
                        dict(ledger_readback_complete=False), dict(reference_results_used_as_input=True),
                        dict(scope='ORIGINAL_EXPECTED_EXECUTION_ONLY')]:
            with self.subTest(changes=changes):
                report=self.compare(dict(self.native,**changes))
                self.assertEqual(report['status'],'NOT_PROVEN')
                self.assertIsNone(report['candidate'])

    def test_same_net_cannot_hide_fee_or_candle_clock_change(self):
        c=copy.deepcopy(self.native)
        c['events'][1]['fees']='0.0499'
        c['ledger_totals']=strings(totals(c['events']))
        result=self.compare(c)
        self.assertEqual(result['status'],'DIFFERENCE')
        self.assertEqual(result['net_difference'],'0.0000')
        self.assertEqual(result['first_execution_difference']['detail'][0],'fees')

    def test_independent_balance_disagrees(self):
        c = dict(self.native, ledger_totals=dict(self.native['ledger_totals'], realized_net='1'))
        self.assertEqual(self.compare(c)['reason'],'NATIVE_EVENT_TOTALS_DISAGREE_WITH_LEDGER')

    def test_missing_tail_checked_and_first_dollars_diff(self):
        c=copy.deepcopy(self.native)
        c['events'][1]['realized']='3.0000'
        c['ledger_totals']=strings(totals(c['events']))
        c['terminal_positions']={'OTHERUSDT':'1'}
        result=self.compare(c)
        self.assertEqual(result['status'],'DIFFERENCE')
        self.assertEqual(result['net_difference'],'-1.7975')
        self.assertFalse(result['terminal_positions_match'])
        self.assertEqual(result['first_execution_difference']['E'],self.a+MINUTE)


if __name__ == '__main__':
    unittest.main()
