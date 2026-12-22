import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from c11_fresh_modeled_receipt import LOG_RECEIPT, MARKER, from_job_log, receipt, verify


class FreshModeledReceipt(unittest.TestCase):
    def test_wrong_missing_duplicate_and_exact_partitions(self):
        exact, image, attempt = 'a'*40, 'sha256:'+'d'*64, 7
        with TemporaryDirectory() as root:
            directory = Path(root)
            rows = []
            for part in range(8):
                row = dict(partition=part, keys=2, rows=6, trace_sha256='b'*64)
                log = MARKER+json.dumps(row)
                with self.assertRaisesRegex(ValueError, 'WRONG_PARTITION'):
                    receipt(log,exact,(part+1)%8,image,attempt)
                with self.assertRaisesRegex(ValueError, 'READBACK_MISSING'):
                    receipt(log+'\n'+log,exact,part,image,attempt)
                f = directory / f'modeled-{part}.json'
                current = receipt(log,exact,part,image,attempt)
                f.write_text(json.dumps(current))
                hosted = '2026-01-01T00:00:00Z '+LOG_RECEIPT+f.read_text()
                self.assertEqual(from_job_log(hosted,exact,part,image,attempt),current)
                for wrong_image, wrong_attempt in ((image,attempt+1),('sha256:'+'e'*64,attempt)):
                    with self.assertRaisesRegex(ValueError,'WRONG_OR_DUPLICATE_RECEIPT'):
                        from_job_log(hosted,exact,part,wrong_image,wrong_attempt)

                rows.append(f)
            verify(rows,exact,attempt)
            for invalid, code in ((rows[:-1],'REQUIRED_PARTITION_MISSING'),
                                  (rows+[rows[-1]],'WRONG_OR_DUPLICATE_RECEIPT')):
                with self.assertRaisesRegex(ValueError,code):
                    verify(invalid,exact,attempt)
            with self.assertRaisesRegex(ValueError,'WRONG_OR_DUPLICATE_RECEIPT'):
                verify(rows,'c'*40,attempt)


if __name__=='__main__':
    unittest.main()
