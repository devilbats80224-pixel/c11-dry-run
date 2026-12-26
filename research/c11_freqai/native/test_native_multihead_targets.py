import unittest
import pandas as pd
import numpy as np
from native_multihead_targets import build_targets, configure_multihead

class Tests(unittest.TestCase):
    def test_complete_forward_target_and_gap(self):
        df=pd.DataFrame({'date':pd.date_range('2024-01-01',periods=8,freq='min',tz='UTC'),'open':[10.]*8,'high':[10,99,12,10,10,10,10,10],'low':[9,1,8,9,9,9,9,9]})
        got=build_targets(df,(2,))
        # Skip immediate next bar (huge swing), enter at bar2 open; 2 held bars.
        self.assertAlmostEqual(got['&-h2_downside'].iloc[0],20)
        self.assertEqual(got['&-h2_tail5'].iloc[0],1)
        self.assertEqual(got['&-h2_tail10'].iloc[0],1)
        self.assertTrue(got['&-h2_downside'].tail(3).isna().all())
        gap=df.drop(index=2).reset_index(drop=True)
        self.assertTrue(np.isnan(build_targets(gap,(2,))['&-h2_tail5'].iloc[0]))
    def test_config_uses_native_freqai_namespace(self):
        original={'strategy':'C11CausalFreqAI','freqai':{'feature_parameters':{'label_period_candles':15},'model_training_parameters':{'n_jobs':1,'n_estimators':32}}}
        cfg=configure_multihead(original)
        self.assertEqual(cfg['freqai']['feature_parameters']['label_period_candles'],241)
        self.assertEqual(cfg['freqai']['model_training_parameters']['max_depth'],3)
        self.assertEqual(original['freqai']['feature_parameters']['label_period_candles'],15)
        self.assertNotIn('model_training_parameters',cfg)
if __name__=='__main__':unittest.main()
