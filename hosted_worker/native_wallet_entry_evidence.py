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


def export_closes(journal, trades):
    """Observe actual terminal orders; separate uncovered partial lifecycles."""
    trades = tuple(trades)
    entries = export_entries(journal, trades)["events"]
    closed, not_projected = [], []
    e_by_pair = {(x["symbol"], x["entry_E"]): x for x in entries}
    for trade in trades:
        if trade.is_open:
            continue
        pair = trade.pair
        symbol = pair.split('/')[0] + 'USDT'
        matching = [row[0] for order in trade.orders if order.ft_order_side == 'buy'
                    for row in journal.db.execute(
                        "SELECT end_ms FROM c11_paper_buy_receipt WHERE pair=? AND reference=?",
                        (pair, order.order_id))]
        expect(len(matching) == 1, "C11_NATIVE_EXIT_ENTRY_NOT_BOUND", pair)
        entry_e, = matching
        entry = e_by_pair[(symbol, entry_e)]
        if getattr(trade, 'exit_order_status', None) == 'paper_history_adjusted':
            not_projected.append((symbol, entry_e, 'HISTORICAL_CORRECTION_NOT_NATIVE_EXIT'))
            continue
        sells = [o for o in trade.orders if o.ft_order_side == 'sell' and o.status == 'closed'
                 and o.ft_is_open is False and o.safe_filled > 0]
        if len(sells) != 1:
            not_projected.append((symbol, entry_e, 'PER_ORDER_PARTIAL_ECONOMICS_NOT_PROJECTED'))
            continue
        sell, = sells
        expect(sell.ft_pair == pair and sold_ms(sell) > entry_e and
               sell.order_id.startswith('dry_run_sell_') and
               Decimal(str(sell.safe_filled)) == Decimal(entry["quantity"]) and
               sell.average == trade.close_rate,
               "C11_NATIVE_EXIT_ORDER_UNBOUND", pair)
        slot = journal.db.execute(
            "SELECT close_ms,close_reason FROM c11_slot_claim WHERE pair=? AND entry_ms=?",
            (pair, entry_e)).fetchone()
        expect(slot is not None and slot[0] is not None and slot[1] == trade.exit_reason,
               "C11_NATIVE_EXIT_SLOT_NOT_RECONCILED", pair)
        reason = trade.exit_reason
        if reason != 'stop_loss':
            expect(journal.settled_route(trade, sells) == slot,
                   "C11_NATIVE_EXIT_ROUTE_UNBOUND", pair)
        q, p, fee, funding, net = map(lambda x: Decimal(str(x)), (
            sell.safe_filled, sell.average, trade.fee_close,
            trade.funding_fees, trade.close_profit_abs))
        expect(all(x.is_finite() for x in (q, p, fee, funding, net)) and min(q, p) > 0
               and fee >= 0, "C11_NATIVE_EXIT_ECONOMICS", pair)
        closed.append(dict(symbol=symbol, entry_E=entry_e, sequence=1, event="EXIT",
                           reason=reason, quantity=str(q), price=str(p),
                           fees=str(q*p*fee), funding=str(funding), realized=str(net),
                           fee_basis="PERSISTED_TRADE_FEE_RATE", actual_simulated_fill_ms=sold_ms(sell),
                           slot_release_ms=slot[0],
                           clock_basis="ACTUAL_SIMULATED_FILL_TIME_NOT_ARCHIVED_PROXY"))
    return dict(scope="NATIVE_ISOLATED_SINGLE_FILL_FULL_EXIT_EVIDENCE_ONLY",
                events=sorted(closed, key=lambda r: (r["entry_E"], r["symbol"])),
                not_projected=sorted(not_projected))


def sold_ms(order):
    stamp = order.order_filled_utc
    return 0 if stamp is None else int(stamp.timestamp()*1000)
