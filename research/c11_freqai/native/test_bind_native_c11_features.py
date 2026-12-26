import unittest
import pandas as pd
import numpy as np
from native_multihead_targets import bind_c11_features

class TestBind(unittest.TestCase):
    def test_exact_dates_only_no_forward_fill(self):
        dates=pd.date_range('2026-12-19',periods=3,freq='min',tz='UTC')
        f=pd.DataFrame({'date':dates,'close':[1,2,3]})
        p=pd.DataFrame({'date':dates[[0,2]],'oi_change_5m_pct':[10,20]})
        r=bind_c11_features(f,p,['oi_change_5m_pct'])
        self.assertEqual(r['%-c11-oi_change_5m_pct'].iloc[0],10)
        self.assertTrue(np.isnan(r['%-c11-oi_change_5m_pct'].iloc[1]))
        self.assertEqual(r['%-c11-oi_change_5m_pct'].iloc[2],20)
        with self.assertRaises(ValueError):bind_c11_features(f,p,p.columns)
        with self.assertRaises(ValueError):bind_c11_features(f,p.iloc[[0,0]],['oi_change_5m_pct'])
if __name__=='__main__':unittest.main()
