import unittest
from multihead_candidate_model import split,payload,boundary

class TestMultiheadModel(unittest.TestCase):
    def row(self,E,exit_E):
        return {'candidate_E':E,'feature_cutoff_E':E-60000,'causal_features_only':{'pct_atr15':1},
                'future_proxy_labels_not_features':{'60':{'exit_bar_close_E':exit_E,'net_bps_fee_plus_10bps_each_side':50,'favorable_pct':6,'adverse_pct':2}}}
    def test_purge_at_horizon(self):
        a=boundary('2026-10-25T00:00:00');b=boundary('2026-11-01T00:00:00')
        rows=[self.row(a-100,a),self.row(a-100,a-1),self.row(a,a+1),self.row(b-100,b+1),self.row(b,b+100)]
        self.assertEqual(split(rows,60),([rows[1]],[rows[2]],[rows[4]]))
    def test_disjoint_label_fields(self):
        r=self.row(100000,200000)
        self.assertEqual(payload(r,60,'net'),50)
        self.assertEqual(payload(r,60,'downside'),2)
        self.assertEqual(payload(r,60,'tail5'),1)
        self.assertEqual(payload(r,60,'tail10'),0)
        self.assertEqual(set(r['causal_features_only']),{'pct_atr15'})

if __name__=='__main__':unittest.main()
