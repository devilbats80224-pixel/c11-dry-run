import hashlib,unittest,zipfile,tempfile,os
from pathlib import Path
import numpy as np
from native_later_feature_panel import csv_rows,align,oi_visible_at_dense_close

class TestNativeLaterInput(unittest.TestCase):
    def test_verified_membership_and_checksum(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('C11_TEST_TMP')) as t:
            p=Path(t)/'source.zip'
            with zipfile.ZipFile(p,'w') as z:z.writestr('source.csv','x,y\n1,2\n')
            h=hashlib.sha256(p.read_bytes()).hexdigest()
            c=p.with_name('source.zip.CHECKSUM');c.write_text(f'{h}  source.zip\n')
            r={'zip':p.name,'sha256':h,'checksum_sha256':hashlib.sha256(c.read_bytes()).hexdigest()}
            self.assertEqual(list(csv_rows(p,r)),[{'x':'1','y':'2'}])
            c.write_text(f'{h}  other.zip\n')
            with self.assertRaises(ValueError):list(csv_rows(p,r))
            r['checksum_sha256']=hashlib.sha256(c.read_bytes()).hexdigest()
            with self.assertRaises(ValueError):list(csv_rows(p,r))
    def test_quote_and_closed_time(self):
        a=np.asarray([[1,3,.5,2,10,100,20],[2,4,1,3,20,200,50]],float)
        z,ends=align(a,np.asarray([0,60000]),2)
        self.assertEqual(z.tolist(),[[1,4,.5,3,300]])
        self.assertEqual(ends.tolist(),[120000])
    def test_dense_oi_availability_never_after_intended_decision(self):
        # On a 5m grid, latest source row must wait for ten actual minutes.
        f=300000; c=10*f; times=np.arange(0,11)*f; vals=np.arange(1,12,dtype=float)
        for i in range(5):
            E=c+i*60000
            latest,values=oi_visible_at_dense_close((times,vals),E)
            self.assertLessEqual(latest+2*f,E+60000)
            self.assertGreater(latest+3*f,E+60000)
        latest,_=oi_visible_at_dense_close((times,vals),c)
        self.assertEqual(latest,c-2*f)
        # Real 5m offer cutoff is E-1m (phase four); existing offer features
        # should match because modeled OI arrived exactly at E.
        latest,_=oi_visible_at_dense_close((times,vals),c-60000)
        self.assertEqual(latest,c-2*f)
if __name__=='__main__':unittest.main()
