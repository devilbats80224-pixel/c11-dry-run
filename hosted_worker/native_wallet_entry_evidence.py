"""Diagnostic projection of independently persisted paper buy evidence.

Only called in the disconnected hosted fixture; no original expected results
or production database path are accepted as input.
"""
from decimal import Decimal, ROUND_HALF_UP


def expect(ok, marker, pair=None):
    if not ok:
        raise ValueError(marker, pair)


def export_entries(journal, trades):
    receipts = journal.db.execute("""
        SELECT r.pair,r.end_ms,r.reference,i.qty,r.fill_price,r.filled_ms
        FROM c11_paper_buy_receipt r
        JOIN intents i ON i.kind='entry' AND i.pair=r.pair AND i.end_ms=r.end_ms AND i.ref=r.reference
        ORDER BY r.end_ms,r.pair,r.reference
    """).fetchall()
    expect(len(receipts) == journal.db.execute(
        "SELECT count(*) FROM c11_paper_buy_receipt").fetchone()[0],
        "C11_NATIVE_ENTRY_RECEIPT_INTENT_MISSING")
    finished = {}
    for trade in trades:
        expect(trade.is_short is False, "C11_NATIVE_ENTRY_UNEXPECTED_SHORT", trade.pair)
        for order in trade.orders:
            if order.ft_order_side == 'buy' and order.status == 'closed' and order.safe_filled > 0:
                expect(order.order_id not in finished, "C11_NATIVE_ENTRY_DUPLICATE_ORDER", trade.pair)
                finished[order.order_id] = (trade, order)
    expect(len(finished) == len(receipts), "C11_NATIVE_ENTRY_ORDER_RECEIPT_COUNT")
    seen = set()
    events = []
    for pair, end, ref, qty, fill, stamp in receipts:
        expect((pair, end) not in seen and ref in finished, "C11_NATIVE_ENTRY_DUPLICATE_OR_UNKNOWN", pair)
        seen.add((pair, end))
        trade, order = finished[ref]
        attested_time = order.order_filled_utc
        expect(trade.pair == pair and journal.native_entry(trade, ref, qty)
               and order.average == fill and attested_time is not None
               and int(attested_time.timestamp()*1000) == stamp and stamp >= end,
               "C11_NATIVE_ENTRY_READBACK_DIVERGENCE", pair)
        base, quote = pair.split('/')
        expect(quote == 'USDT:USDT' and base.isalnum(), "C11_NATIVE_ENTRY_PAIR_FORMAT", pair)
        q, rate, lev, fee_rate = map(lambda x: Decimal(str(x)), (qty, fill, trade.leverage, trade.fee_open))
        expect(all(v.is_finite() for v in (q, rate, lev, fee_rate))
               and min(q, rate, lev) > 0 and fee_rate >= 0,
               "C11_NATIVE_ENTRY_ECONOMICS", pair)
        events.append(dict(symbol=base+'USDT', entry_E=end, sequence=0,
                           event="ENTRY", reason="ENTRY", bar_E=end, route=trade.enter_tag,
                           quantity=str(q), price=str(rate), margin=str(q*rate/lev),
                           fees=str((q*rate*fee_rate).quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP)),
                           fee_basis="PERSISTED_TRADE_FEE_RATE",
                           actual_simulated_fill_ms=stamp,
                           clock_basis="ACTUAL_SIMULATED_FILL_TIME_NOT_ARCHIVED_PROXY"))
    return dict(scope="NATIVE_ISOLATED_PAPER_ENTRY_EVIDENCE_ONLY", events=events)
