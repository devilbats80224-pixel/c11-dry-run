import unittest

from c11_tape import decode, recovered_minute_grid


class RecoveredMinuteGridTests(unittest.TestCase):
    def test_varied_outages(self):
        rows = [[i * 60_000, i] for i in range(15)]
        for size in (1, 4, 11, 15):
            stream, receipt = recovered_minute_grid(rows, size)
            self.assertEqual(stream, rows)
            self.assertEqual(receipt["recovered"], size)
            self.assertEqual(receipt["duplicate_ignored"], 1)

    def test_reject_duplicate_archive_rows(self):
        with self.assertRaisesRegex(ValueError, "contiguous source"):
            recovered_minute_grid([[0, 0], [0, 1]], 1)


class StrategyInputProjectionTests(unittest.TestCase):
    def test_decoders_preserve_all_ohlcv_and_quote_fields_at_each_width(self):
        row = [0, 0.03855, 0.03873, 0.03844, 0.03865, 1446702.0, 55806.55339]
        for provider in ("ccxt", "nautilus"):
            for interval in ("1m", "5m", "15m"):
                with self.subTest(provider=provider, interval=interval):
                    self.assertEqual(decode(provider, "NIGHTUSDT", interval, [row]), [row])

    def test_does_not_round_misaligned_archive_times(self):
        row = [1, 10.0, 11.0, 9.0, 10.0, 100.0, 1000.0]
        for provider in ("ccxt", "nautilus"):
            with self.assertRaisesRegex(ValueError, "boundary"):
                decode(provider, "NIGHTUSDT", "5m", [row])
