import unittest

from live_pair import Book, final_wire


class LivePairAccounting(unittest.TestCase):
    def event(self, **changes):
        event = dict(s="BTCUSDT", i="1m", x=True, t=0, T=59999, o="10",
                     h="11", l="9", c="10", v="1", q="10", n=1, V="0", Q="0", B="0")
        return {"data": {"k": dict(event, **changes)}}

    def test_identical_close_rule_for_both_paths(self):
        for changes in ({"x": False}, {"i": "15m"}, {"s": "UNKNOWN"}):
            self.assertIsNone(final_wire(self.event(**changes)))
        book = Book()
        sym, row = final_wire(self.event())
        for provider in ("ccxt", "nautilus"):
            self.assertTrue(book.put(provider, sym, row, "ws"))
        self.assertEqual(book.rows["ccxt", sym, 0][0], book.rows["nautilus", sym, 0][0])

    def test_duplicate_is_measured_not_hidden_by_storage(self):
        book = Book()
        sym, row = final_wire(self.event())
        self.assertTrue(book.put("ccxt", sym, row, "ws"))
        self.assertFalse(book.put("ccxt", sym, row, "rest"))
        _, amended = final_wire(self.event(c="10.1"))
        self.assertFalse(book.put("ccxt", sym, amended, "rest"))
        self.assertEqual((len(book.rows), book.duplicates, book.conflicts), (1, 2, 1))
