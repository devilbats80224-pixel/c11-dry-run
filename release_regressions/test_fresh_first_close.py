import unittest
from fresh_first_close import check

E=1_800_000
KEY='a'*64

def fixture():
    return dict(
        genesis=dict(schema='FRESH_NATIVE_EMPTY_READONLY',dry_run=True,wallet_usdt=1000,
                     trades=0,orders=0,held=0,pending=0,unconfirmed=0,volume=KEY),
        writer=dict(schema='C11_FRESH_FIRST_CLOSE_WRITER_V1',volume=KEY,old=0,new=1,start_ms=E-1),
        oi=dict(source=KEY,end_ms=E,observed_ms=E+5,source_ms=E-20,final=True,
                qualified=['AAAUSDT','LATEUSDT']),
        expected_source=KEY,max_age_ms=25,now_ms=E+900_000,
        receipts=[dict(status='ORIGINAL_NATIVE_CALLBACK',schema='c11-entry-verdict-v1',
                       phase='primary',route='c11_primary',volume=KEY,end_ms=E,
                       observed_ms=E+99,symbol=s,reason=r)
                  for s,r in [('AAAUSDT','NO_PRIMARY_SIGNAL'),('LATEUSDT','PRIMARY_SIGNAL_ONLY')]])

class FirstClose(unittest.TestCase):
    def test_coverage_not_outcome(self):
        self.assertEqual(check(**fixture()),('AAAUSDT','LATEUSDT'))
    def test_rejects_gap_stale_epoch_double_writer(self):
        for mutate in (
            lambda x:x['receipts'].pop(),
            lambda x:x['receipts'].append(x['receipts'][0]),
            lambda x:x['receipts'][0].update(status='SYNTHETIC'),
            lambda x:x['receipts'][0].update(end_ms=E+900_000),
            lambda x:x['oi'].update(source_ms=E-21),
            lambda x:x['oi'].update(source='b'*64),
            lambda x:x['oi'].update(final=False),
            lambda x:x['writer'].update(new=2),
            lambda x:x['genesis'].update(held=1),
            lambda x:x['genesis'].update(dry_run=False),
        ):
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                data=fixture()
                mutate(data)
                check(**data)

if __name__=='__main__':
    unittest.main()
