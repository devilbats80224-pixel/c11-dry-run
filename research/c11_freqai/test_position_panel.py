import unittest
from unittest.mock import patch
import numpy as np
from position_panel import *

class PositionPanel(unittest.TestCase):
    def test_partial_entry_and_exit(self):
        self.assertEqual(full_bar_first_close(MIN+1),3*MIN)
        self.assertEqual(full_bar_first_close(MIN),2*MIN)
        self.assertEqual(list(decision_clocks(MIN+1,11*MIN)),[5*MIN])
        self.assertEqual(list(decision_clocks(MIN,11*MIN+1)),[5*MIN,10*MIN])
    def test_no_future_or_boundary_leak(self):
        clock=np.arange(1,82)*MIN
        px=np.tile([100.,101.,99.,100.],(81,1))
        px[0,1]=9999 # partial/pre-entry bar excluded
        data=(clock,px)
        with patch('position_panel.market_features',return_value={}):
            before=feature_state(data,None,100.,MIN+1,5*MIN,6*MIN)
            changed=px.copy();changed[5:,1]*=100
            after=feature_state((clock,changed),None,100.,MIN+1,5*MIN,6*MIN)
        self.assertEqual(before,after)
        self.assertAlmostEqual(before[0]['earned_peak_pct'],1.)
        self.assertLessEqual(before[1]+10*MIN,6*MIN)
        self.assertIsNone(feature_state((np.delete(clock,2),np.delete(px,2,axis=0)),None,100.,MIN+1,5*MIN,6*MIN))
    def test_future_labels_and_purge(self):
        clock=np.arange(1,82)*MIN;px=np.tile([100.,105.,95.,101.],(81,1))
        a,s=future_path(clock,px,6*MIN,15,10*MIN,80*MIN)
        self.assertEqual(s,'known');self.assertTrue(a['extends_after_original_exit'])
        self.assertEqual(a['label_maturity_E'],21*MIN)
        self.assertAlmostEqual(a['keep_vs_delayed_exit_gross_pct'],1.)
        self.assertEqual(future_path(clock,px,6*MIN,15,99*MIN,21*MIN),(None,'split_purge'))
        self.assertEqual(future_path(np.delete(clock,8),np.delete(px,8,axis=0),6*MIN,15,99*MIN,80*MIN),(None,'source_gap'))
if __name__=='__main__':unittest.main()
