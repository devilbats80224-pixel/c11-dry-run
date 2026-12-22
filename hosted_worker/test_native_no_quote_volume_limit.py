"""Synthetic original strategy sizing; no mocks on the P3 sizing path."""
import unittest
from types import SimpleNamespace
from c11_native_rules import EntryFacts, paper_entry
from paper_p3_intent_c3oi_capped import PaperP3Intents

META = dict(lot=1., tick=.01, minnotional=10., maxqty=10_000., minqty=1., maxcost=100_000.)
TIERS = (dict(maxLeverage=5, minNotional=0, maxNotional=100_000),)


def facts(q5, qh, *, free=1000., meta=META, atr=True):
    return EntryFacts('TEST/USDT:USDT', 'TESTUSDT', 900000, 10., 1000., free,
                      q5, qh, meta, TIERS, (), False, False, atr)


class VolumeIndependentNativeSizing(unittest.TestCase):
    def test_sizing_and_plan_volume_independent(self):
        slots = SimpleNamespace(allow=lambda *_: True)
        good = paper_entry(facts(1_000_000., 1_000_000.), slots=slots,
                           buffered_liquidation=lambda *_: 8.)
        # Existing one-third wallet budget, simulated-fill reserve, 5x and lot floor.
        self.assertEqual(good.quantity, 158.)
        for both in ((8000.,1000000.), (100.,1000000.), (0., 0.), (None,None), (100000., 0.)):
            with self.subTest(both=both):
                r = paper_entry(facts(*both), slots=slots, buffered_liquidation=lambda *_: 8.)
                self.assertEqual(r, good)

    def test_original_p3_prepare_and_confirm_guard_unchanged(self):
        args = dict(pair='TEST/USDT:USDT', E_ms=900000, side='long',
                    realized_wallet=1000., available_margin=1000., pending_margin=0.,
                    entry_price=10.,)
        sizing = dict(requested_margin=1000./3, leverage=5,
                      quote_volume_5m=None, quote_volume_1h=None,
                      market_max_quantity=10000, quantity_step=1., price_tick=.01,
                      min_notional=10., eligible_notional_bracket=100000,
                      tier_quality='BUNDLED_STATIC_PROXY')
        for changes, permitted in (({}, True), ({'entry_price': 10.01}, False),
                                   ({'quantity': 159.}, False),
                                   ({'available_margin': 50.}, False)):
            with self.subTest(changes=changes):
                intents = PaperP3Intents()
                plan = intents.prepare(**args, **sizing, enforce_quote_volume_cap=False)
                self.assertEqual(float(plan['quantity']), 158.)
                result = intents.confirm(**(dict(args, quantity=158.) | changes))
                self.assertIs(result['permit'], permitted)
        with self.assertRaisesRegex(ValueError, 'QUOTE_VOLUME_5M_INVALID'):
            PaperP3Intents().prepare(**args, **sizing)

    def test_existing_rejections_preserved(self):
        slots = SimpleNamespace(allow=lambda *_: True)
        for obj,gate,price in (
            (facts(100000.,1000000.,free=0.), slots, 8.),
            (facts(100000.,1000000.,meta=dict(META,maxqty=.5,minqty=0.)), slots, 8.),
            (facts(100000.,1000000.,atr=False), slots, 8.),
            (facts(100000.,1000000.), SimpleNamespace(allow=lambda *_:False), 8.),
            (facts(100000.,1000000.), slots, 9.5),
        ):
            self.assertIsNone(paper_entry(obj, slots=gate, buffered_liquidation=lambda *_: price))

if __name__ == '__main__':
    unittest.main()
