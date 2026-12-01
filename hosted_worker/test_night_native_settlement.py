"""Historical paper fill test: actual order core, no live account or L2 request."""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace as N
from unittest.mock import patch

from ccxt import TICK_SIZE
from freqtrade.enums import MarginMode, TradingMode
from freqtrade.exchange import Exchange
from freqtrade.persistence import Order, Trade, init_db
from freqtrade.wallets import Wallets
from pandas import DataFrame, to_datetime

from auto_cold_archive import retained_minute_prefix
from closed_minute_basis import project_closed_minutes
from cold_prefix import ColdPrefixAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, HOUR, MINUTE, QUARTER, SegmentStart
from campaign_journal import CampaignJournal
from c11_native_rules import archived_buffered_liquidation
from c11_paper_exchange import C11PaperExchange
from c11_primary_decision_seam_v1.primary_seam import BoundOI, Scope
from C11NativePaperCandidate import C11NativePaperCandidate
from entry_verdict_receipt import ADMISSION, DIAGNOSTIC_SINK
from native_candles import NativeCandles
from native_worker import PaperBot, config_for
from runtime_facts import EntryClock, NativeEvidence
from standalone_policy import StandalonePolicy, market_meta
from test_night_archived_decision import FIXTURE, KEEP, PAIR, SYMBOL, select
from verify_night_retained_public import open_projection

ENTRY_PIN = '5b575a0ad9f2352a837c4e7d278bd6222ed00b09ac3fc3138c8213a555629b4d'


def read(path, pin):
    raw = Path(path).read_bytes()
    assert sha256(raw).hexdigest() == pin, 'C11_NIGHT_SETTLEMENT_SOURCE_PIN'
    return json.loads(raw)


def install_retained_lineage(db, doc, rows, entry, now):
    end, listing = doc['end_exclusive'], entry['listing']
    origin, cutoff = doc['origin'], doc['cutoff']
    assert end == KEEP and cutoff == end - QUARTER
    native = tuple(ClosedBar(row[0], row[0] + MINUTE, *row[1:]) for row in rows)
    db.record(SYMBOL, MINUTE, native)
    assert db.contract_segment(SYMBOL, listing, now) is None
    fact = N(symbol=SYMBOL, pair=PAIR, origin=listing, boundary=end, generation=1)
    owner = N(store=db, phase_allows=lambda: True, tap=N(current=lambda offered: offered is fact),
              check_store=lambda: None)
    causal_prefix = db.range(SYMBOL, MINUTE, origin, cutoff, now)
    assert len(causal_prefix) == 6015 and causal_prefix == native[:-15]
    source, prepared = retained_minute_prefix(fact, causal_prefix, now, end + MINUTE, origin, Event())
    lane = ColdPrefixAdmission({SYMBOL: source}, lambda: now)
    try:
        assert lane.install(owner, fact, prepared), 'C11_NIGHT_OWNER_RETAINED_INSTALL_REFUSED'
    finally:
        lane.close()
    bound = db.contract_segment(SYMBOL, listing, now)
    assert bound is not None and bound.open_ms == origin, 'C11_NIGHT_RETAINED_LINEAGE_MISSING'
    fives = project_closed_minutes(db, SYMBOL, FIVE, end - 45 * MINUTE, end, now)
    quarters = project_closed_minutes(db, SYMBOL, QUARTER, end - 260 * QUARTER, end, now)
    assert len(fives) == 9 and len(quarters) == 260
    db.record(SYMBOL, FIVE, fives)
    db.record(SYMBOL, QUARTER, quarters[-1:])
    return quarters, fives[-1]


def exercise_settlement(tape, entry, *, archived_atr, retained=None):
    end = KEEP
    now = end + 4000
    clock = datetime.fromtimestamp(now / 1000, timezone.utc)
    assert entry['end'] == end and entry['symbol'] == SYMBOL
    archive_clock, archive_known, vals = entry['atr_state_evidence']
    assert archive_clock == end and archive_known is True and len(vals) == 5 and vals[0] > 0 and vals[1] > 0
    raw = select(entry['minute'], MINUTE, 30, end, 'complete')
    fives = select(tape['five'], FIVE, 400, end, 'complete')
    quarters = select(tape['quarter'], QUARTER, 260, end, 'complete')
    (basis_clock, quote) = entry['next_minute_open_quote_proxy']
    assert basis_clock == end
    prior_hour = entry['hour']
    assert prior_hour[0] + HOUR == end // HOUR * HOUR
    paper_wallet = entry['flat_sim_wallet']
    scope = Scope(SYMBOL, end)
    (_, anchor), (_, current) = tape['cases'][str(end)]['oi']
    ratio = Decimal(current) / Decimal(anchor) - 1
    candidate = N(pair=PAIR, symbol=SYMBOL, generation=1, rank=1, ratio=ratio,
                  expires_ns=MINUTE * 1_000_000, received_at=datetime.fromtimestamp(
                      end / 1000, timezone.utc).isoformat())
    cfg = config_for(paper_wallet, [PAIR])
    cfg['amend_last_stake_amount'] = False
    market = dict(id=SYMBOL, symbol=PAIR, active=True, linear=True, swap=True, settle='USDT', quote='USDT',
                  base='NIGHT', contractSize=1., precision={'amount': 1., 'price': .00001},
                  limits={'cost': {'max': None}}, info={'onboardDate': entry['listing'],
                                                       'filters': entry['filters']})
    ex = object.__new__(C11PaperExchange)
    ex._config = cfg
    ex._is_demo_trading = False
    ex.trading_mode = TradingMode.FUTURES
    ex.margin_mode = MarginMode.ISOLATED
    ex._exchange_ws = ex._api_async = None
    ex._dry_run_open_orders = {}
    ex._markets = {PAIR: market}
    ex._leverage_tiers = {PAIR: entry['tiers']}
    ex._api = N(id='binance', name='Binance', precisionMode=TICK_SIZE)
    ex.get_proxy_coin = lambda: 'USDT'
    ex.exchange_has = lambda _: True
    ex.get_option = lambda _k, default=None: default
    ex.price_to_precision = lambda _p, v, **_k: round(v, 5)
    ex.amount_to_contract_precision = lambda _p, v: round(v)
    ex.amount_to_precision = lambda _p, v: round(v)
    ex._amount_to_contracts = ex._contracts_to_amount = lambda _p, v: v
    ex.get_fee = lambda *_a, **_k: .0005
    ex.get_pair_base_currency = lambda _p: 'NIGHT'
    ex.get_pair_quote_currency = lambda _p: 'USDT'
    ex.get_max_leverage = lambda *_: 50.
    ex.get_min_pair_stake_amount = lambda *_: 1.
    ex.get_max_pair_stake_amount = lambda *_: float('inf')
    ex.get_liquidation_price = lambda *_a, **_k: .041
    ex.add_dry_order_fee = lambda _p, o, _m: {**o, 'fee': dict(cost=o['cost']*.0005, currency='USDT', rate=.0005)}
    bot = object.__new__(PaperBot)
    bot.config = cfg
    bot.exchange = ex
    bot.trading_mode = TradingMode.FUTURES
    bot.margin_mode = MarginMode.ISOLATED
    bot.buffered_liquidation = archived_buffered_liquidation
    bot._notify_enter = lambda *_a, **_k: None
    bot.feed = N(candidate=lambda p: candidate if p == PAIR else None)
    bot.observer = N(current_point=lambda s, t: (candidate.generation, candidate.rank, ratio)
                      if s == SYMBOL and end <= t < end + MINUTE else None)
    bot.strategy = object.__new__(C11NativePaperCandidate)
    bot.strategy.entry_plan = None
    bot.strategy.config = cfg
    calls, events = [], []

    def orderbook(_ex, pair, limit):
        assert pair == PAIR and limit == 20
        calls.append((pair, limit))
        # Explicit orderbook adapter: native simulator consumes a historical
        # 1m open (observed after E), not a historical exchange bid/ask/size.
        # Quantity proxy uses the PREVIOUS minute's closed tape, not future
        # volume nor the wanted size. None of this authorizes a real order.
        return {'symbol': pair, 'timestamp': now, 'asks': [[quote, raw[-1].volume]],
                'bids': [[raw[-1].low, raw[-1].volume]]}

    with TemporaryDirectory(prefix='c11-night-isolated-paper-') as root:
        root = Path(root)
        init_db('sqlite:///' + str(root / 'trades.sqlite'))
        journal = CampaignJournal(str(root / 'intents.sqlite'))
        db = CausalBars(str(root / 'causal.sqlite'))
        journal.ready = True
        bot.entry_journal = bot.slots = journal
        bot.policy = object.__new__(StandalonePolicy)
        bot.policy.slots, bot.policy.bars = journal, db
        bot.policy.candles = NativeCandles(db)
        bot.policy.facts = NativeEvidence(bot.policy, market_meta)
        # The positive is explicitly an archival clock adapter, not an
        # assertion that we reconstructed the runtime's complete listing
        # lineage. First run the unmodified evidence reader and record its
        # actual refusal without an approved retained checkpoint.
        if archived_atr:
            def archived_entry_clock(owner, pair, e, expiry):
                assert (owner, pair, e) == (bot, PAIR, archive_clock)
                return EntryClock(pair, e, raw[-1].close, expiry, archive_known)
            bot.policy.facts.entry_clock = archived_entry_clock
        if retained is None:
            db.set_segment(SegmentStart(SYMBOL, fives[0].open_ms, fives[0].received_ms))
            for width, rows in ((MINUTE, raw), (FIVE, fives), (QUARTER, quarters)):
                db.record(SYMBOL, width, rows)
        else:
            assert archived_atr is False  # forbid the archived-clock adapter
            quarters, exact_five = install_retained_lineage(db, *retained, entry, now)
            assert exact_five.quote == fives[-1].quote, 'C11_NIGHT_RECONSTRUCTED_QUOTE_DRIFT'
        db.record(SYMBOL, HOUR, [ClosedBar(prior_hour[0], prior_hour[0] + HOUR, *prior_hour[1:])])
        state = db.rpd_progress(SYMBOL, end, now)
        assert state is not None and state.next_open == end

        def features(pair):
            assert pair == PAIR
            stamped = db.inputs(SYMBOL, end, now, state=state.closed())
            assert stamped
            return dict(stamped, as_of_ms=now, bound_oi=BoundOI(scope, ratio*100, end, end+MINUTE))

        bot.strategy.primary_inputs = features
        frame = DataFrame([(r.open_ms, *r.payload()[:5]) for r in quarters],
                          columns=['date', 'open', 'high', 'low', 'close', 'volume'])
        frame['date'] = to_datetime(frame['date'], unit='ms', utc=True)
        bot.wallets = Wallets(cfg, ex)
        assert Trade.get_trades().all() == [] and Order.session.query(Order).count() == 0
        assert bot.wallets.get_available_stake_amount() == paper_wallet
        token = ADMISSION.set(trace := {'pair': PAIR, 'end': None, 'reason': None, 'attempted': False})
        diagnostic = DIAGNOSTIC_SINK.set(events.append)
        try:
            with patch('time.time_ns', return_value=now * 1_000_000),                  patch('time.monotonic_ns', return_value=1),                  patch('freqtrade.strategy.interface.dt_now', return_value=clock),                  patch('freqtrade.freqtradebot.datetime', wraps=datetime) as ft_clock,                  patch('freqtrade.exchange.exchange.dt_now', return_value=clock),                  patch('freqtrade.persistence.trade_model.dt_ts', return_value=now),                  patch.object(Exchange, 'fetch_l2_order_book', orderbook):
                ft_clock.now.return_value = clock
                if not archived_atr and retained is None:
                    assert db.contract_segment(SYMBOL, entry['listing'], now) is None
                    atr_status, atr_data = bot.policy.facts.features.warm(bot, PAIR, end, allow_fetch=False)
                    assert atr_status == 'ATR_ER_TRUSTED_ORIGIN_REQUIRED' and atr_data is None, (
                        'C11_NIGHT_NEGATIVE_SOURCE_AUTHORITY', atr_status)
                if retained is not None:
                    status, facts = bot.policy.facts.features.warm(bot, PAIR, end, allow_fetch=False)
                    assert status == 'ATR_ER_KNOWN' and facts and facts['E'] == end, (
                        'C11_NIGHT_NATIVE_ATR_RECONSTRUCTION', status)
                    print('C11_NIGHT_NATIVE_ATR_RECONSTRUCTED_BEFORE_ENTRY', status, end, flush=True)
                df = bot.strategy.advise_entry(frame, {'pair': PAIR})
                direction, tag = bot.strategy.get_entry_signal(PAIR, '15m', df)
                assert direction and tag == 'c11_primary' and trace.get('primary_receipt')
                result = bot.execute_entry(PAIR, bot.wallets.get_trade_stake_amount(PAIR, 3), enter_tag=tag)
            receipts = [(r['reason'], r['phase']) for r in map(json.loads, events)]
            if not archived_atr and retained is None:
                assert not result and not calls and Trade.get_trades().all() == []
                assert ('ENTRY_FACTS_ATR_UNAVAILABLE', 'order') in receipts, receipts
                print('C11_NIGHT_REAL_ORDER_PATH_REJECTS_UNBOUND_ATR_ORIGIN', atr_status, receipts, flush=True)
                return
            assert result, ('C11_NIGHT_CLOSED_PAPER_ORDER_NOT_CREATED', receipts)
            assert len(calls) == 1 and trace.get('primary_receipt_accepted') is True
            t, = Trade.get_open_trades()
            order, = t.orders
            actual = (t.amount, t.stake_amount, t.open_rate, t.stop_loss, t.leverage)
            assert (t.amount, t.open_rate, t.leverage) == (65970, .051, 5) and isclose(
                t.stake_amount, 672.894, rel_tol=0, abs_tol=1e-10), (
                    'C11_NIGHT_ARCHIVED_PAPER_SIZE_DIFFERS', 'expected', (65970, 672.894, .051, 5), 'actual', actual)
            receipt = journal.paper_buy_receipt(PAIR, end, order.order_id)
            assert (receipt is not None and journal.owns(t) and order.status == 'closed'
                    and order.safe_filled == t.amount and ('NATIVE_ORDER_SENT', 'order') in receipts)
            # Separate SQLite readback, not just an ORM's in-session object.
            with sqlite3.connect(f'file:{root / "trades.sqlite"}?mode=ro', uri=True) as reopened:
                rows = reopened.execute(
                    'SELECT amount,stake_amount,open_rate,stop_loss,leverage FROM trades'
                ).fetchall()
                assert rows == [actual] and reopened.execute('SELECT count(*) FROM orders').fetchone() == (1,)
            kind = 'RECONSTRUCTED_ATR' if retained is not None else 'ARCHIVED_ATR'
            print('C11_NIGHT_HISTORICAL_BAR_OPEN_PROXY_NATIVE_PAPER_FILL_PERSISTED', kind, actual, flush=True)
        finally:
            ADMISSION.reset(token)
            DIAGNOSTIC_SINK.reset(diagnostic)
            Trade.session.remove()
            db.db.close()
            journal.db.close()


if __name__ == '__main__':
    tape = read(sys.argv[1], FIXTURE)
    entry = read(sys.argv[2], ENTRY_PIN)
    exercise_settlement(tape, entry, archived_atr=False)
    exercise_settlement(tape, entry, archived_atr=True)
    if len(sys.argv) == 5:
        retained = open_projection(Path(sys.argv[3]), Path(sys.argv[4]))
        exercise_settlement(tape, entry, archived_atr=False, retained=retained)
    else:
        assert len(sys.argv) == 3
