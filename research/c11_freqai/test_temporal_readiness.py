import unittest
from dataclasses import replace
from temporal_readiness import *

class Tests(unittest.TestCase):
    def setUp(self):
        self.d=10*DAY
        d=self.d
        self.c=Candidate("XUSDT","new","actual",d,d-MINUTE,d-MINUTE,d-10*MINUTE,d,d,d+MINUTE,d,2,False)
        self.m=Model("XUSDT","m","actual",d-3*DAY,d-DAY,d-DAY,True,d-DAY+1,d-DAY+2,d+MINUTE)
        self.p=Prediction("XUSDT","new","m",d-MINUTE,d,d,1,True)
    def check(self,status,c=None,m=None,p=None):
        r=evaluate(c or self.c,m or self.m,p or self.p)
        self.assertEqual(status,r.status)
        self.assertEqual("none" if status in (Readiness.READY_ACTUAL,Readiness.READY_HISTORICAL) else "original-policy-once",r.fallback)
    def test_first_return_and_foreign(self):
        self.check(Readiness.READY_ACTUAL)
        self.check(Readiness.READY_ACTUAL,c=replace(self.c,spell_number=1))
        self.check(Readiness.FOREIGN_OR_STALE,p=replace(self.p,generation="old"))
        self.check(Readiness.FOREIGN_OR_STALE,c=replace(self.c,roster_expires_ms=self.d))
    def test_late_or_missing_source(self):
        self.check(Readiness.MISSING_OI,c=replace(self.c,missing_oi=True))
        self.check(Readiness.SOURCE_LATE,c=replace(self.c,oi_visible_ms=self.d+1))
        self.check(Readiness.SOURCE_LATE,c=replace(self.c,price_visible_ms=self.d+1))
    def test_model_delayed_expired_label(self):
        self.check(Readiness.MODEL_UNREADY,m=replace(self.m,training_complete_ms=self.d+1))
        self.check(Readiness.MODEL_UNREADY,m=replace(self.m,training_complete_ms=None))
        self.check(Readiness.MODEL_EXPIRED,m=replace(self.m,expires_ms=self.d))
        self.check(Readiness.LABEL_LATE,m=replace(self.m,latest_label_maturity_ms=self.m.train_end_ms+1))
        self.check(Readiness.DO_PREDICT,p=replace(self.p,do_predict=0))
        self.check(Readiness.DO_PREDICT,p=replace(self.p,do_predict=-1))
        self.check(Readiness.DO_PREDICT,p=replace(self.p,finite=False))
    def test_modeled_not_actual(self):
        c=replace(self.c,clock_kind="modeled")
        m=replace(self.m,clock_kind="modeled",training_complete_ms=None,model_visible_ms=None,expires_ms=None)
        p=replace(self.p,observed_ms=None)
        self.check(Readiness.READY_HISTORICAL,c,m,p)
        self.check(Readiness.MODEL_TRAINING_TEMPORAL_HELD,c,replace(m,training_features_visible_proved=False),p)
        self.check(Readiness.FOREIGN_OR_STALE,c,replace(m,training_complete_ms=self.d),p)
    def test_roster_spells_first_return_and_gap(self):
        from audit_temporal_readiness import roster_spells
        d=self.d
        def clock(e,syms):
            return {"decision_E":e,"source_T":e-MODELED_OI_DELAY,"candidates":[{"symbol":s} for s in syms]}
        clocks=[clock(d,["X"]),clock(d+5*MINUTE,["Y"]),clock(d+10*MINUTE,["X"])]
        spells, counts, initial=roster_spells(clocks)
        self.assertEqual(initial,{"X"})
        self.assertEqual(counts,{"X":2,"Y":1})
        self.assertEqual(spells["X",d+10*MINUTE],(d+10*MINUTE,2,d))
        with self.assertRaisesRegex(ValueError,"noncontiguous roster"):
            roster_spells([clocks[0],clocks[2]])
        with self.assertRaisesRegex(ValueError,"duplicate roster"):
            roster_spells([clock(d,["X","X"])])
    def test_dense_design_and_maturity(self):
        self.assertEqual([False]*4+[True],[modeled_dense_alignment(self.d+i*MINUTE) for i in range(5)])
        for i in range(5):
            decision=self.d+(i+1)*MINUTE
            self.assertLessEqual(modeled_available_oi_label(decision)+MODELED_OI_DELAY,decision)
        self.assertEqual(self.d+241*MINUTE,model_label_maturity(self.d))
        self.assertEqual((self.d-2*DAY,self.d,self.d+DAY),modeled_window(self.d,self.d+MINUTE))

if __name__=="__main__":unittest.main()
