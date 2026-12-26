import hashlib,unittest,zipfile,tempfile,os
from pathlib import Path
import numpy as np
from native_later_feature_panel import csv_rows,align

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
if __name__=='__main__':unittest.main()
