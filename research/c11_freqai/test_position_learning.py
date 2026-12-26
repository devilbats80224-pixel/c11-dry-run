import unittest
from position_learning import *

def row(sym,entry,ret,tail,adv=1.0):
    return dict(month="OCT",symbol=sym,campaign_entry_E=entry,features={"earned_peak_pct":1.5},
                future_price_proxy_outcomes={str(h):dict(
                    keep_vs_delayed_exit_gross_pct=ret,favorable_pct=tail,adverse_pct=adv) for h in HORIZONS})

class PolicyTests(unittest.TestCase):
    def test_campaign_weight_not_row_count(self):
        rows=[row("A",1,1.,10.)]*10+[row("B",2,-1.,10.)]
        self.assertAlmostEqual(evaluate(rows,np.zeros(11,bool))["horizons"]["15"]["weighted_proxy_return_pct"],0.)
    def test_tail_hold_gate(self):
        rows=[row("A",1,4.,10.),row("B",2,-6.,.1)]
        hold=evaluate(rows,np.array([False,False]))
        too=evaluate(rows,np.array([True,True]))
        self.assertGreater(objective(too),objective(hold))
        self.assertFalse(retention_ok(too))
        self.assertIsNone(select_policy([dict(eligible=False,metrics=too)],hold))
        good=evaluate(rows,np.array([False,True]))
        self.assertTrue(retention_ok(good))
        self.assertEqual(select_policy([dict(eligible=True,metrics=good)],hold)["metrics"],good)
        self.assertIsNone(select_policy([dict(eligible=True,metrics=hold)],hold))
    def test_unknown_source_not_accepted(self):
        r=row("A",1,0.,0.)
        self.assertTrue(complete(r))
        r['features']['oi_change_24h_pct']=None
        self.assertFalse(complete(r))

if __name__=='__main__':unittest.main()
