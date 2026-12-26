import unittest
import numpy as np
from causal_trade_features import held_excursions, causal_oi, closed_return, merge_oi_rows

class CausalFeaturesTest(unittest.TestCase):
    def test_boundary_bars_excluded(self):
        clock=np.arange(0,6)*60000
        px=np.array([[10,99,1,10],[10,12,8,10],[10,11,9,10],[10,12,8,10],[10,99,1,10],[10,999,0.1,10]],float)
        out=held_excursions(clock,px,0,4*60000,10)
        self.assertEqual(out['held_full_bars'],3)
        self.assertAlmostEqual(out['mfe_pct_lower_bound'],20)
        self.assertAlmostEqual(out['mae_pct_lower_bound'],20)
    def test_gap_holds(self):
        clock=np.array([60000,180000]);px=np.array([[10,11,9,10],[10,11,9,10]],float)
        self.assertIsNone(held_excursions(clock,px,0,240000,10))
    def test_no_future_features(self):
        clock=np.arange(0,7)*60000;close=np.array([10,11,12,13,1000,2000,3000],float)
        self.assertAlmostEqual(closed_return(clock,close,180000,2),100*(13/11-1))
        oi=np.arange(4)*300000;val=[100,110,121,1000]
        self.assertAlmostEqual(causal_oi(oi,val,900000,2),21)
        self.assertIsNone(causal_oi(oi,val,600000,2))
        self.assertIsNone(causal_oi(oi[::2],val[::2],900000,2))

    def test_interior_zero_is_flagged_not_confused_with_endpoint(self):
        from causal_trade_features import causal_oi_quality
        clock=np.arange(4)*300000
        q=causal_oi_quality(clock,[100,0,121,1000],900000,2)
        self.assertAlmostEqual(q['endpoint_change_pct'],21)
        self.assertEqual(q['interior_zero_count'],1)
        self.assertIsNone(causal_oi(clock,[100,0,121,1000],900000,2))
        self.assertIsNone(causal_oi_quality(clock,[0,100,121,1000],900000,2)['endpoint_change_pct'])

    def test_conflicting_source_timestamp_not_filled(self):
        self.assertEqual(merge_oi_rows([(0,'100.00'),(300000,'110')],[(0,'100'),(300000,'111'),(600000,'121')]),[(0,'100'),(600000,'121')])

if __name__=='__main__':unittest.main()
