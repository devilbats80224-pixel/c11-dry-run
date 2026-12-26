import unittest
from native_futures_threshold_probe import funding_rows,market_from_snapshot,parsed_futures_tiers

class TestNativeFutureProbe(unittest.TestCase):
    def setUp(self):
        step=4*3600000;self.step=step;self.start=2*step;self.stop=14*step
        self.rows=[{'fundingTime':i*step+3,'fundingRate':0.001,'markPrice':20} for i in range(16)]
    def test_exact_payment_clock(self):
        rows,step=funding_rows(self.rows,self.start,self.stop);self.assertEqual(step,self.step);self.assertEqual(len(rows),14);self.assertEqual(rows[1][0],self.start+3)
    def test_duplicate_gap_missing_refused(self):
        for bad in (self.rows[:4]+self.rows[5:], self.rows[:4]+[self.rows[3]]+self.rows[4:],self.rows[2:]):
            with self.assertRaises(ValueError):funding_rows(bad,self.start,self.stop)
    def test_zero_or_nan_mark_refused(self):
        for mark in (0,float('nan')):
            rows=[dict(x) for x in self.rows];rows[5]['markPrice']=mark
            with self.assertRaises(ValueError):funding_rows(rows,self.start,self.stop)
    def test_futures_identity_not_spot(self):
        pair='AAA/USDT:USDT';r={'symbol':pair,'linear':True,'swap':True,'contractSize':1.0,'precision':{},'limits':{}}
        self.assertFalse(market_from_snapshot(pair,{'records':{pair:r}},{pair:[{}]})['spot'])
        with self.assertRaises(ValueError):market_from_snapshot(pair,{'records':{pair:r}},{})
        r['swap']=False
        with self.assertRaises(ValueError):market_from_snapshot(pair,{'records':{pair:r}},{pair:[{}]})
    def test_native_maintenance_projection(self):
        pair='AAA/USDT:USDT';r={'minNotional':0,'maxNotional':1000,'maintenanceMarginRate':.01,'maxLeverage':10,'info':{'cum':'3.5'}}
        class Native:
            def parse_leverage_tier(self,row):return {k:row[k] for k in ('minNotional','maxNotional','maintenanceMarginRate','maxLeverage')}|{'maintAmt':float(row['info']['cum'])}
        self.assertEqual(parsed_futures_tiers(Native(),pair,{pair:[r]})[0]['maintAmt'],3.5)
        class Broken:
            def parse_leverage_tier(self,row):return row
        with self.assertRaises(ValueError):parsed_futures_tiers(Broken(),pair,{pair:[r]})
        r['info']={}
        with self.assertRaises(ValueError):parsed_futures_tiers(Native(),pair,{pair:[r]})
if __name__=='__main__':unittest.main()
