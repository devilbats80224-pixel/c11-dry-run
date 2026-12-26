import unittest
from baseline_labels import reconstruct, chronology_partition


def fill(e, col, side, qty, price, net=None, reason='ENTRY'):
    return dict(E=e,col=col,side=side,qty=qty,price=price,fees=0.1,funding=0.0,net=net,reason=reason,execution_clock=e)


def closed(symbol, entry, exit, qty, entry_price, exit_price):
    return dict(symbol=symbol,entry_E=entry,exit_bar_E=exit,entry=entry_price,exit=exit_price,qty=qty,net=5,reason='TRAIL')


class LifecycleTest(unittest.TestCase):
    def test_partials_and_terminal_are_distinct(self):
        fills=[fill(100,0,'BUY',10,2),fill(110,0,'SELL',4,3,4,'PARTIAL'),fill(120,1,'BUY',5,5),fill(130,0,'SELL',6,4,5,'TRAIL')]
        trades,open_count=reconstruct(fills,[closed('TESTUSDT',100,130,6,2,4)])
        self.assertEqual(open_count,1)
        self.assertEqual(len(trades),1)
        self.assertEqual(trades[0]['label_net_u'],'9')
        self.assertEqual(trades[0]['label_net_bps_notional'],'4.5E+3')
        self.assertEqual(trades[0]['partial_count'],1)
        self.assertEqual(trades[0]['exit_reason'],'TRAIL')
        self.assertEqual(trades[0]['label_positive'],True)

    def test_unmatched_and_overclose_fail(self):
        rows=[fill(100,0,'BUY',10,2),fill(120,0,'SELL',11,3,1,'TRAIL')]
        with self.assertRaises(ValueError):reconstruct(rows,[])
        with self.assertRaises(ValueError):reconstruct([fill(100,0,'BUY',10,2),fill(120,0,'SELL',10,3,1,'TRAIL')],[])

    def test_training_outcome_must_mature_before_holdout(self):
        rows=[dict(entry_E=10,exit_E=20),dict(entry_E=15,exit_E=45),dict(entry_E=40,exit_E=50)]
        result=chronology_partition(rows,40)
        self.assertEqual(result,['TRAIN','BOUNDARY_HELD','HOLDOUT'])

if __name__=='__main__':unittest.main()
