import unittest
import numpy as np
from candidate_panel import future_proxy

class CandidatePanelTest(unittest.TestCase):
    def test_post_signal_delayed_entry_and_cost(self):
        clock=np.arange(10)*60000
        px=np.array([[10.,11.,9.,10.]]*10)
        px[3]=[1000,1000,1,1000] # decision bar, forbidden
        px[4]=[1000,1000,1,1000] # first post-close minute, not entry
        px[5]=[10,11,9,10]
        px[6]=[10,12,8,11]
        px[7]=[11,13,10,12]
        x=future_proxy(clock,px,3*60000,3)
        self.assertAlmostEqual(x['net_bps_fee_only'],(12/10-1-0.0005*(1+12/10))*10000)
        self.assertEqual(x['entry_bar_close_E'],5*60000)
        self.assertAlmostEqual(x['adverse_pct'],20)
    def test_missing_future_sample_not_labeled(self):
        clock=np.array([0,60000,120000,240000,300000])
        px=np.array([[10.,11.,9.,10.]]*len(clock))
        self.assertIsNone(future_proxy(clock,px,0,3))

if __name__=='__main__':unittest.main()
