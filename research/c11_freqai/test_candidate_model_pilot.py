import unittest
from candidate_model_pilot import boundary,partition,measure

class CandidateModelPilotTest(unittest.TestCase):
    def test_purge_future_label_crossing_cutoff(self):
        a=boundary('2026-10-25T00:00:00')
        b=boundary('2026-11-01T00:00:00')
        def row(E,end):
            return {'candidate_E':E,'causal_features_only':{'x':1},'future_proxy_labels_not_features':{'60':{'exit_bar_close_E':end}}}
        rows=[row(a-100,a-1),row(a-100,a),row(a,a+10),row(b-100,b+1),row(b,b+10)]
        self.assertEqual(partition(rows),([rows[0]],[rows[2]],[rows[4]]))
    def test_selection_not_wallet_and_tail_retention(self):
        rows=[{'future_proxy_labels_not_features':{'60':{'net_bps_fee_plus_10bps_each_side':v,'favorable_pct':tail}}} for v,tail in [(100,6),(-50,0)]]
        d=measure(rows,[0,1],0.5,60)
        self.assertEqual((d['selected'],d['sum_proxy_bps'],d['tail5pct_selected'],d['tail5pct_total']),(1,-50,0,1))

if __name__=='__main__':unittest.main()
