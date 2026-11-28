"""CI-only auditor for a disposable Freqtrade fill and its first risk evaluation.

Call with events captured from the actual installed Worker and its original
paper journal. An acknowledged intent or successful runner call is not a fill.
This module cannot construct a Worker, request data, create a trade or enable
a runtime mode. Tests run it with network denied and no deployed volumes.
"""
from datetime import datetime, timezone
import sqlite3
from pathlib import Path


def require_local_lifecycle(*, ledger, pair, symbol, end, actual_wire,
                            committed, callbacks, analyzed, risk):
    """Verify the causal worker, native cache, persistence and protection readback."""
    path = Path(ledger).resolve(strict=True)
    fixture = Path('/c11-paper')
    assert path.parent == fixture and path.name == 'trades.c11.paper.sqlite', (
        'C11_LIFECYCLE_EXPECTED_EXACT_DISPOSABLE_LEDGER')
    assert ('1m', symbol, end) in actual_wire, (
        'C11_LIFECYCLE_AUTHENTICATED_REQUEST_NOT_SENT', symbol, end)
    assert (symbol, end) in committed, (
        'C11_LIFECYCLE_CANONICAL_CLOSE_NOT_COMMITTED', symbol, end)
    assert callbacks.count((pair, end, 'ORIGINAL_NATIVE_CALLBACK')) == 1, (
        'C11_LIFECYCLE_EXPECTED_ONE_ORIGINAL_CALLBACK', pair, end)
    assert analyzed == (pair, end, 1, 'c11_primary'), (
        'C11_LIFECYCLE_NATIVE_ANALYZED_ENTRY_NOT_CACHED', analyzed)
    with sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        rows = db.execute(
            'SELECT t.id,t.open_rate,t.initial_stop_loss,o.filled,o.average,'
            'o.status,o.ft_is_open,o.order_filled_date FROM trades t JOIN orders o ON t.id=o.ft_trade_id '
            'WHERE t.pair=? AND t.is_short=0 AND o.ft_order_side=? AND o.side=?',
            (pair,'buy','buy'),
        ).fetchall()
    assert len(rows) == 1, ('C11_LIFECYCLE_EXPECTED_ONE_PERSISTED_BUY', len(rows))
    trade_id,rate,initial_stop,filled,average,status,open_order,filled_at = rows[0]
    assert status == 'closed' and not open_order and filled > 0 and average == rate, (
        'C11_LIFECYCLE_ORDER_DID_NOT_PROVE_FILLED', status, bool(open_order))
    assert filled_at, 'C11_LIFECYCLE_NO_NATIVE_FILL_CLOCK'
    stamp = datetime.fromisoformat(filled_at)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    fill_ms = int(stamp.timestamp()*1000)
    assert end <= fill_ms < end+60_000, ('C11_LIFECYCLE_FILL_NOT_IN_AUTHORIZED_MINUTE', fill_ms, end)
    assert 0 < initial_stop < rate, 'C11_LIFECYCLE_FILLED_BUT_INITIAL_STOP_MISSING'
    assert risk is not None and risk[0] == trade_id and risk[1] > end and risk[2] == rate, (
        'C11_LIFECYCLE_FIRST_NATIVE_PROTECTION_NOT_PROVEN', risk)
