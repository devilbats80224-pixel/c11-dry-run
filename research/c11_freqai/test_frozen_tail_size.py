import unittest
from frozen_tail_size import score_values,scale_scores

class TailSizeTest(unittest.TestCase):
    def test_probability_consistent_and_risk_floor(self):
        score=score_values([-1,.8],[2,.9],[0,4])
        self.assertAlmostEqual(score[0],0)
        self.assertAlmostEqual(score[1],2.)
    def test_monotonic_bounded(self):
        self.assertEqual(scale_scores([-1,0,.5,1,2],0,1).tolist(),[.5,.5,.75,1.,1.])
        with self.assertRaises(ValueError):scale_scores([1],2,2)
if __name__=='__main__':unittest.main()
