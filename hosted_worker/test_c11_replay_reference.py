"""Regression checks for the independent golden comparator."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import unittest
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from c11_replay_reference import check_current_shard, diff, read_trace, verify_reference


class ReferenceTest(unittest.TestCase):
    def test_changed_missing_added_are_distinct(self):
        a, b, c = [(i, 'TEST', 'c11_primary') for i in range(3)]
        result = diff({a: {}, b: {'signal': False}}, {b: {'signal': 0}, c: {}})
        self.assertEqual((result['missing'], result['changed'], result['added']), (1, 1, 1))
        self.assertEqual(result['changed_keys_and_fields'], [(b, ['signal'])])

    def test_duplicate_never_counts_as_match(self):
        line = b'{"bar_E":1,"symbol":"TEST","route":"c11_primary"}'
        with self.assertRaisesRegex(ValueError, 'INVALID_OR_DUPLICATE_TRACE_KEY'):
            read_trace([line,line], {})

    def test_wrong_strategy_refuses_even_without_reading_trace(self):
        root = Path(__file__).resolve().parent / 'public_replay_reference'
        manifest = json.loads((root / 'manifest.json').read_text())
        with self.assertRaisesRegex(ValueError, 'GOLDEN_REFERENCE_MISMATCH'):
            verify_reference(manifest, root / 'november.jsonl.gz', {},
                             source_sha=manifest['source_fixture_sha256'],
                             oi_sha=manifest['oi_fixture_sha256'], expected_strategy='wrong')


    def test_current_shard_refuses_wrong_image_or_missing_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder/'source.sha').write_text('current\n')
            (folder/'image.iid').write_text('old_image\n')
            with self.assertRaisesRegex(ValueError, 'IMAGE_OR_SOURCE_MISMATCH'):
                check_current_shard(folder, 0, {}, 'current', 'new_image')
            for lane in ('primary','modeled'):
                (folder/f'{lane}.log').write_text('')
            with self.assertRaisesRegex(ValueError, 'MISSING_EXACT_PACKAGED_RECEIPTS'):
                check_current_shard(folder, 0, {}, 'current', 'old_image')


    def test_candidate_cannot_rebless_snapshot_by_changing_adjacent_manifest(self):
        checked = Path(__file__).resolve().parent / 'public_replay_reference'
        manifest = json.loads((checked/'manifest.json').read_bytes())
        lines = gzip.decompress((checked/'november.jsonl.gz').read_bytes()).splitlines()
        rows = [json.loads(line) for line in lines]
        plan = {'expected': sorted({(row['bar_E'],row['symbol']) for row in rows})}
        rows[0]['unreviewed_candidate_only_change'] = True
        lines[0] = json.dumps(rows[0]).encode()
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory)/'november.jsonl.gz'
            snapshot.write_bytes(gzip.compress(b'\n'.join(lines)+b'\n'))
            manifest['snapshot_sha256'] = sha256(snapshot.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, 'GOLDEN_REFERENCE_MISMATCH'):
                verify_reference(manifest,snapshot,plan,source_sha=manifest['source_fixture_sha256'],
                                 oi_sha=manifest['oi_fixture_sha256'],
                                 expected_strategy=manifest['package_zip_sha256'])


if __name__ == '__main__':
    unittest.main()
