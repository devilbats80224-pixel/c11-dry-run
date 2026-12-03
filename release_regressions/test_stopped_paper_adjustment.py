"""Synthetic regression for a one-row, stopped paper-ledger adjustment."""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import stopped_paper_adjustment as adjustment

PAIR = 'SYNTH/USDT:USDT'
ENTRY = 1795894200000
REF = 'dry_run_buy_synthetic_lifecycle'
PLAN = dict(trade_id=1, pair=PAIR, buy_ref=REF, entry_ms=ENTRY,
            close_ms=ENTRY+1_800_000, quantity='1.5', open_rate='10',
            close_rate='9.5', fee_open='0.0005', fee_close='0.0005',
            funding='0', net='-0.76462500', archive_sha256='1'*64,
            funding_sha256='2'*64, approval='synthetic test only')
RAW = json.dumps(PLAN, sort_keys=True).encode()
DIGEST = sha256(RAW).hexdigest()


class StoppedPaperAdjustment(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.ledger = self.root / 'trades.c11.paper.sqlite'
        self.journal = self.root / 'intents.sqlite'
        with sqlite3.connect(self.ledger) as db:
            db.executescript("""
            CREATE TABLE trades (id INTEGER PRIMARY KEY, pair, is_short, leverage, trading_mode,
                amount, open_rate, fee_open, fee_close, is_open, close_rate, close_rate_requested,
                close_date, close_profit, close_profit_abs, realized_profit, funding_fees,
                funding_fee_running, exit_reason, exit_order_status);
            CREATE TABLE orders (ft_trade_id, order_id, ft_order_side, ft_pair, status,
                ft_is_open, filled, average, order_filled_date);
            CREATE TABLE trade_custom_data (ft_trade_id, cd_key, cd_type, cd_value, created_at);
            CREATE TABLE sentinel (value);
            INSERT INTO sentinel VALUES ('untouched');
            """)
            db.execute("INSERT INTO trades VALUES (1,?,0,5,'futures',1.5,10,.0005,.0005,1,NULL,NULL,NULL,NULL,NULL,0,0,0,NULL,NULL)", (PAIR,))
            db.execute("INSERT INTO orders VALUES (1,?,'buy',?,'closed',0,1.5,10,?)",
                       (REF, PAIR, '2026-11-28 18:10:01.000000'))
            db.execute("UPDATE orders SET order_filled_date=?", (adjustment.utc_iso(ENTRY+1_000),))
        with sqlite3.connect(self.journal) as db:
            db.executescript("""
            CREATE TABLE intents (kind, pair, end_ms, qty, ref);
            CREATE TABLE c11_slot_claim (pair, entry_ms, close_ms);
            CREATE TABLE c11_route_exit (trade_id);
            CREATE TABLE c11_paper_buy_precommit (pair);
            """)
            db.execute("INSERT INTO intents VALUES ('entry',?,?,1.5,?)", (PAIR,ENTRY,REF))
            db.execute("INSERT INTO c11_slot_claim VALUES (?,?,NULL)", (PAIR,ENTRY))

    def test_one_posting_and_no_native_order(self):
        @contextmanager
        def lease():
            yield lambda: True
        first = adjustment.apply_stopped(self.root, RAW, DIGEST, lease)
        self.assertEqual(first, 'applied-to-stopped-paper')
        self.assertEqual(adjustment.apply_stopped(self.root, RAW, DIGEST, lease), 'already-exact')
        with sqlite3.connect(self.ledger) as db:
            self.assertEqual(db.execute("SELECT is_open,close_profit_abs FROM trades").fetchone(), (0,-.764625))
            self.assertEqual(db.execute("SELECT order_id FROM orders").fetchall(), [(REF,)])
            self.assertEqual(db.execute("SELECT count(*) FROM trade_custom_data").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT value FROM sentinel").fetchall(), [('untouched',)])
        with sqlite3.connect(self.journal) as db:
            self.assertEqual(db.execute("SELECT close_ms FROM c11_slot_claim").fetchone(), (None,))

    def test_atr_history_requires_explicit_typed_reason_and_preserves_buy(self):
        @contextmanager
        def lease():
            yield lambda: True
        plan = dict(PLAN, cause='ORIGINAL_ARMED_TRAIL_INTRABAR')
        raw = json.dumps(plan, sort_keys=True).encode()
        self.assertEqual(adjustment.apply_stopped(self.root, raw, sha256(raw).hexdigest(), lease),
                         'applied-to-stopped-paper')
        with sqlite3.connect(self.ledger) as db:
            self.assertEqual(db.execute("SELECT is_open,exit_reason,exit_order_status FROM trades").fetchone(),
                             (0, plan['cause'], 'paper_history_adjusted'))
            self.assertEqual(db.execute("SELECT order_id FROM orders").fetchall(), [(REF,)])
        self.assertEqual(adjustment.apply_stopped(self.root, raw, sha256(raw).hexdigest(), lease),
                         'already-exact')

    def test_two_atr_adjustments_are_atomic_and_idempotent(self):
        pair = 'SYNTH2/USDT:USDT'
        ref = 'dry_run_buy_synthetic_second'
        with sqlite3.connect(self.ledger) as db:
            db.execute("INSERT INTO trades VALUES (2,?,0,5,'futures',1.5,10,.0005,.0005,1,NULL,NULL,NULL,NULL,NULL,0,0,0,NULL,NULL)", (pair,))
            db.execute("INSERT INTO orders VALUES (2,?,'buy',?,'closed',0,1.5,10,?)",
                       (ref, pair, adjustment.utc_iso(ENTRY+1_000)))
        with sqlite3.connect(self.journal) as db:
            db.execute("INSERT INTO intents VALUES ('entry',?,?,1.5,?)", (pair,ENTRY,ref))
            db.execute("INSERT INTO c11_slot_claim VALUES (?,?,NULL)", (pair,ENTRY))
        @contextmanager
        def lease():
            yield lambda: True
        first = dict(PLAN, cause='ORIGINAL_ARMED_TRAIL_INTRABAR')
        second = dict(first, trade_id=2, pair=pair, buy_ref=ref)
        def apply(rows):
            raw = json.dumps(rows, sort_keys=True).encode()
            return adjustment.apply_stopped(self.root, raw, sha256(raw).hexdigest(), lease)
        with self.assertRaisesRegex(ValueError, 'C11_ADJUSTMENT_TOTAL_DIVERGED'):
            apply([first, dict(second, net='0')])
        with sqlite3.connect(self.ledger) as db:
            self.assertEqual(db.execute("SELECT is_open FROM trades ORDER BY id").fetchall(), [(1,), (1,)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM trade_custom_data").fetchone(), (0,))
        self.assertEqual(apply([first, second]), 'applied-to-stopped-paper')
        self.assertEqual(apply([first, second]), 'already-exact')
        with sqlite3.connect(self.ledger) as db:
            self.assertEqual(db.execute("SELECT is_open FROM trades ORDER BY id").fetchall(), [(0,), (0,)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM orders WHERE ft_order_side <> 'buy'").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM trade_custom_data").fetchone(), (2,))

    def test_verified_backup_must_match_locked_state(self):
        @contextmanager
        def lease():
            yield lambda: True
        before = (adjustment.fingerprint(self.ledger), adjustment.fingerprint(self.journal))
        with self.assertRaisesRegex(ValueError, 'C11_STOPPED_PAPER_BACKUP_DIVERGED'):
            adjustment.apply_stopped(self.root, RAW, DIGEST, lease, reference=(before[0], '0'*64))
        self.assertEqual((adjustment.fingerprint(self.ledger), adjustment.fingerprint(self.journal)), before)
        self.assertEqual(adjustment.apply_stopped(self.root, RAW, DIGEST, lease, reference=before),
                         'applied-to-stopped-paper')

    def test_never_write_when_lease_never_valid_or_lost(self):
        for checks in ((False,), (True, False), (True, True, False)):
            with self.subTest(checks=checks):
                @contextmanager
                def lease():
                    values = iter(checks)
                    yield lambda: next(values, False)
                with self.assertRaisesRegex(ValueError, 'C11_STOPPED_PAPER_EXCLUSIVE'):
                    adjustment.apply_stopped(self.root, RAW, DIGEST, lease)
                with sqlite3.connect(self.ledger) as db:
                    self.assertEqual(db.execute("SELECT is_open FROM trades").fetchone(), (1,))
                    self.assertEqual(db.execute("SELECT count(*) FROM trade_custom_data").fetchone(), (0,))


if __name__ == '__main__':
    unittest.main()
