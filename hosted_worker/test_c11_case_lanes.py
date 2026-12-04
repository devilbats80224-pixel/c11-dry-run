import json
from pathlib import Path
import unittest

from c11_case_lanes import ALL, LANES, plan, verify


class Cases(unittest.TestCase):
    def test_scheduling_retains_every_case_once(self):
        times=json.loads(Path(__file__).with_name('c11-short-observed-seconds.json').read_bytes())
        grouped=plan(times)
        self.assertEqual(len(grouped),LANES)
        self.assertEqual({case for group in grouped for case in group},set(ALL))
        self.assertTrue(all(grouped))
        verify(grouped)
        shorter=[list(x) for x in grouped]
        shorter[0].pop()
        with self.assertRaises(ValueError):
            verify(shorter)
        duplicate=[list(x) for x in grouped]
        duplicate[0].append(duplicate[1][0])
        with self.assertRaises(ValueError):
            verify(duplicate)

    def test_unknown_input_or_no_timing_cannot_drop_tests(self):
        with self.assertRaises(ValueError):
            plan({'bad-test':10})
        self.assertEqual({x for g in plan({}) for x in g},set(ALL))
