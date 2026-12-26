import unittest
from risk_slack_learning import *
class Tests(unittest.TestCase):
    def test_same_bar_stop_before_tail_and_gap(self):
        r=paths(np.array([[100.,115.,90.,110.]]),95.)
        self.assertEqual(r,(-5.000000000000004,5.000000000000004,0.,True))
        r=paths(np.array([[100.,106.,99.,105.],[92.,120.,90.,110.]]),95.)
        self.assertAlmostEqual(r[0],-8.)
        self.assertAlmostEqual(r[2],6.)
    def test_stop_not_widen(self):
        row={'features':{'earned_peak_R':2.}}
        self.assertEqual(proposed_stop(row,105.,100.,20.,1.),94.)
        self.assertAlmostEqual(proposed_stop(row,105.,100.,1.,1.),103.95)
        self.assertEqual(proposed_stop(row,99.,100.,1.,1.),94.)
    def test_predeclare(self):
        self.assertEqual(len(candidates(config())),13)
if __name__=='__main__':unittest.main()
