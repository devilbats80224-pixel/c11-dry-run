"""Regression checks for the independent golden comparator."""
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


if __name__ == '__main__':
    unittest.main()
