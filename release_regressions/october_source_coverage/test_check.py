import unittest

import numpy as np

from check import FIVE, MINUTE, full_groups, history_opens, key_coverage


class SourcePrecedence(unittest.TestCase):
    def test_future_bar_cannot_fill_current_gap(self):
        m = MINUTE
        minutes = np.r_[np.arange(4), np.arange(5, 10)] * m
        opens = full_groups(minutes, FIVE, np)
        self.assertEqual(opens.tolist(), [5 * m])
        self.assertEqual(key_coverage(opens, [5 * m], FIVE, 1, np), 0)
        self.assertEqual(key_coverage(opens, [10 * m], FIVE, 1, np), 1)

    def test_complete_minute_series_owns_overlap(self):
        fallback = [-FIVE, 0, FIVE]
        lower = np.array([0, FIVE, 2 * FIVE])
        self.assertEqual(history_opens(fallback, lower, 0, FIVE, np).tolist(),
                         [-FIVE, 0, FIVE, 2 * FIVE])

    def test_old_warm_bar_does_not_fill_a_newer_hole(self):
        fallback = [-FIVE, 0, FIVE]
        lower = np.array([0, 2 * FIVE])
        opens = history_opens(fallback, lower, 0, FIVE, np)
        self.assertEqual(key_coverage(opens, [2 * FIVE], FIVE, 1, np), 0)

    def test_no_duplication_can_count_as_coverage(self):
        with self.assertRaisesRegex(ValueError, 'REPEATED_OR_UNALIGNED_BAR'):
            history_opens([-FIVE, -FIVE], np.array([0]), 0, FIVE, np)


if __name__ == '__main__':
    unittest.main()
