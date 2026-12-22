import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from c11_fresh_modeled_receipt import MARKER, receipt, verify


class FreshModeledReceipt(unittest.TestCase):
    def test_wrong_missing_duplicate_and_exact_partitions(self):
        exact = 'a'*40
        with TemporaryDirectory() as root:
            directory = Path(root)
            rows = []
            for part in range(8):
                row = dict(partition=part, keys=2, rows=6, trace_sha256='b'*64)
                log = MARKER+json.dumps(row)
                with self.assertRaisesRegex(ValueError, 'WRONG_PARTITION'):
                    receipt(log,exact,(part+1)%8)
                with self.assertRaisesRegex(ValueError, 'READBACK_MISSING'):
                    receipt(log+'\n'+log,exact,part)
                f = directory / f'modeled-{part}.json'
                f.write_text(json.dumps(receipt(log,exact,part)))
                rows.append(f)
            verify(rows,exact)
            for invalid, code in ((rows[:-1],'REQUIRED_PARTITION_MISSING'),
                                  (rows+[rows[-1]],'WRONG_OR_DUPLICATE_RECEIPT')):
                with self.assertRaisesRegex(ValueError,code):
                    verify(invalid,exact)
            with self.assertRaisesRegex(ValueError,'WRONG_OR_DUPLICATE_RECEIPT'):
                verify(rows,'c'*40)


if __name__=='__main__':
    unittest.main()
