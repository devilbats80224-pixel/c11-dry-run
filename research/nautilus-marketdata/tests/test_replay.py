import unittest
from datetime import datetime, timezone
from pathlib import Path
import json

from replay import normalize, replay

FIX=Path(__file__).resolve().parents[1]/"fixtures"/"binance-public.json"
START=int(datetime(2026,10,1,tzinfo=timezone.utc).timestamp()*1000)
M=60_000
class PublicMarketData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f=json.loads(FIX.read_text())["data"]

    def test_both_real_decoders_match_exchange_rows(self):
        for symbol, data in self.f.items():
            for interval,rows in data.items():
                a=normalize("ccxt",symbol,interval,rows)
                b=normalize("nautilus",symbol,interval,rows)
                self.assertEqual(a,b,(symbol,interval))
                self.assertEqual(len(a),len(rows))
                self.assertEqual(a[0].start,START)
                self.assertEqual(a[0].quote_volume, __import__("decimal").Decimal(rows[0][7]))
                self.assertGreater(a[0].trades,0)

    def test_scenarios_use_the_same_tape_and_preserve_delivery(self):
        for source in ("ccxt","nautilus"):
            for missing in (1,4,11):
                with self.subTest(source=source,missing=missing):
                    r=replay(source,self.f,START,missing)
                    self.assertEqual(r["needed_by_symbol"],{s:missing for s in self.f})
                    self.assertEqual(r["submitted_by_symbol"],{s:4 for s in self.f})
                    self.assertEqual(r["fallback_bars"],1)
                    self.assertEqual(r["duplicate_submissions"],0)
                    self.assertTrue(r["fallback_price_differs_and_still_delivered"])
                    self.assertEqual(r["unresolved_gaps"],0)

    def test_invalid_timestamp_rejected_equally(self):
        for source in ("ccxt","nautilus"):
            symbol,data=next(iter(self.f.items()))
            row=list(data["1m"][0]);row[6]+=100
            with self.assertRaises(ValueError):
                normalize(source,symbol,"1m",[row])
