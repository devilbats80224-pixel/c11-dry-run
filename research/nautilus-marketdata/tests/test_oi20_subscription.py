import unittest
from oi20_live import Roster


class RosterTest(unittest.TestCase):
    def fresh(self, gen, keys, expiry=1000):
        return {"status": "FRESH", "generation": gen, "lease_until_ms": expiry,
                "symbols": keys}

    def test_rotates_without_fixed_count_and_keeps_unchanged_symbol(self):
        state = Roster()
        self.assertEqual(state.update(self.fresh(5, ["AUSDT", "BUSDT"]), 700),
                         ({"AUSDT", "BUSDT"}, set()))
        self.assertEqual(state.update(self.fresh(6, ["BUSDT", "CUSDT", "牛来USDT"]), 750),
                         ({"CUSDT", "牛来USDT"}, {"AUSDT"}))
        self.assertEqual(state.update(self.fresh(7, []), 800),
                         (set(), {"BUSDT", "CUSDT", "牛来USDT"}))

    def test_expiry_retains_watch_only_and_old_generation_cannot_rearm(self):
        state = Roster()
        state.update(self.fresh(9, ["AUSDT"]), 700)
        self.assertEqual(state.update({"status": "HELD"}, 800), (set(), set()))
        self.assertEqual(state.update({"status": "HELD"}, 1000), (set(), set()))
        self.assertEqual(state.expiry, 1000)
        self.assertEqual(state.live, {"AUSDT"})
        self.assertEqual(state.update(self.fresh(8, ["BUSDT"], 1100), 1050), (set(), set()))
        self.assertEqual(state.update(self.fresh(10, ["BUSDT"], 1200), 1050),
                         ({"BUSDT"}, {"AUSDT"}))

    def test_same_generation_change_is_not_adopted(self):
        state = Roster()
        state.update(self.fresh(9, ["AUSDT"]), 700)
        with self.assertRaisesRegex(ValueError, "generation"):
            state.update(self.fresh(9, ["BUSDT"]), 800)


    def test_new_same_symbol_lease_cannot_backdate_coverage(self):
        state = Roster()
        state.update(self.fresh(1, ["AUSDT"], 119950), 110000)
        state.update(self.fresh(2, ["AUSDT"], 179950), 120100)
        decision = state.candle_context("AUSDT", 120000, 120400)
        self.assertIsNone(decision["close_generation"])
        self.assertEqual(decision["late_observed_generation"], 2)
        self.assertEqual(state.expected_at(120000), frozenset())

    def test_late_candle_retains_valid_close_generation_after_expiry(self):
        state = Roster()
        state.update(self.fresh(1, ["AUSDT"], 120050), 110000)
        decision = state.candle_context("AUSDT", 120000, 120400)
        self.assertEqual(decision["close_generation"], 1)
        self.assertIsNone(decision["late_observed_generation"])
        self.assertFalse(decision["lease_valid_at_receipt"])

    def test_removed_symbol_is_historical_only_and_no_backdating_new_symbol(self):
        state = Roster()
        state.update(self.fresh(1, ["AUSDT"], 120500), 110000)
        state.update(self.fresh(2, ["BUSDT"], 175000), 120100)
        self.assertEqual(state.expected_at(120000), frozenset({"AUSDT"}))
        self.assertEqual(state.expected_at(120100), frozenset({"BUSDT"}))
        self.assertEqual(state.candle_context("AUSDT", 120000, 120500)["close_generation"], 1)
        self.assertEqual(state.candle_context("BUSDT", 120000, 120500)["late_observed_generation"], 2)
        self.assertIsNone(state.candle_context("BUSDT", 120000, 119999))

    def test_source_clock_is_metadata_not_local_adoption(self):
        state = Roster()
        frame = self.fresh(1, ["AUSDT"], 150000)
        frame["source_received_ms"] = 119950
        state.update(frame, 120100)
        actual = state.candle_context("AUSDT", 120000, 120400)
        self.assertIsNone(actual["close_generation"])
        self.assertEqual(actual["late_observed_generation"], 1)
        self.assertEqual(actual["source_received_ms"], 119950)
        self.assertEqual(actual["roster_adopted_ms"], 120100)
