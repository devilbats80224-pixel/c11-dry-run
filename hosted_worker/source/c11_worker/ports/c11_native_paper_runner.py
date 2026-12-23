"""Native pre-order and pre-exit integration. No production approval is installed."""
from contextlib import nullcontext
from dataclasses import replace
import math
import sqlite3
import time

from entry_verdict_receipt import (ADMISSION, ORDER_FACT, NATIVE_ORDER_DETAIL, mark_native_order_detail,
                                    publish, publish_order_detail)

from c11_native_runner_v1 import C11PreAmountOfflineRunnerV1, SyntheticExchange
from c11_native_rules import ceil_tick, paper_entry
from c11_paper_exchange import C11PaperExchange, PaperEntryQuoteRefused, PaperExecutionUnavailable
from freqtrade.enums import ExitType
from freqtrade.exceptions import OperationalException
from freqtrade.persistence import Trade


class EntryJournal:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS intents (kind TEXT, pair TEXT, end_ms INTEGER, '
                        'qty REAL NOT NULL, ref TEXT, PRIMARY KEY(kind,pair,end_ms))')
        self.db.execute("""CREATE TABLE IF NOT EXISTS c11_paper_buy_receipt (
            pair TEXT NOT NULL, end_ms INTEGER NOT NULL, reference TEXT NOT NULL UNIQUE,
            signal_price REAL NOT NULL, observed_ask REAL NOT NULL, fill_price REAL NOT NULL,
            filled_ms INTEGER NOT NULL, PRIMARY KEY(pair,end_ms))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS c11_paper_buy_precommit (
            pair TEXT NOT NULL, end_ms INTEGER NOT NULL, reference TEXT NOT NULL UNIQUE,
            qty REAL NOT NULL, signal_price REAL NOT NULL, observed_ask REAL NOT NULL,
            fill_price REAL NOT NULL, stop REAL NOT NULL, created_ms INTEGER NOT NULL,
            PRIMARY KEY(pair,end_ms))""")

    def prepare_paper_buy(self, pair, plan, clock, depth, order, *, observed_ask=None, price_tick=None):
        ref=order.get('id')
        created=order.get('timestamp')
        if depth is None:
            ask = observed_ask
            average = order.get('average')
            if (type(average) not in (int,float) or not math.isfinite(average) or average <= 0
                    or type(ask) not in (int,float) or not math.isfinite(ask) or ask <= 0):
                raise OperationalException('C11_PAPER_NATIVE_RECEIPT_PRICE_INVALID')
            stop = ceil_tick(average * .94, price_tick)
            values = (plan.quantity, clock.signal_close, ask, average, stop)
            valid_created = type(created) is int and plan.decision_ms <= created < clock.valid_until_ms
        else:
            values=(plan.quantity,clock.signal_close,depth.asks[0][0],plan.price,plan.stop)
            valid_created = type(created) is int and plan.decision_ms<=depth.received_ms<=created<depth.expires_ms
        if (type(ref) is not str or not ref.startswith(f'dry_run_buy_{pair}_')
                or order.get('symbol')!=pair or order.get('type')!='market'
                or order.get('side')!='buy' or order.get('status')!='closed'
                or order.get('filled')!=plan.quantity or order.get('remaining')!=0
                or order.get('average')!=values[3] or not valid_created
                or not all(math.isfinite(x) and x>0 for x in values)):
            raise OperationalException('C11_PAPER_NATIVE_PRECOMMIT_INVALID')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute("SELECT 1 FROM intents WHERE kind='entry' AND pair=? "
                               "AND end_ms=? AND qty=? AND ref IS NULL",
                               (pair,plan.decision_ms,plan.quantity)).fetchone() is None:
                raise OperationalException('C11_PAPER_NATIVE_PRECOMMIT_NOT_RESERVED')
            self.db.execute('INSERT INTO c11_paper_buy_precommit VALUES (?,?,?,?,?,?,?,?,?)',
                            (pair,plan.decision_ms,ref,*values,created))


    def reserve(self, kind, pair, end_ms, quantity):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            if kind == 'entry' and self.db.execute(
                'SELECT 1 FROM intents WHERE kind=? AND ref IS NULL', (kind,)
            ).fetchone():
                return False
            return self.db.execute('INSERT OR IGNORE INTO intents VALUES (?,?,?,?,NULL)',
                                   (kind, pair, end_ms, quantity)).rowcount == 1

    def acknowledge(self, kind, pair, end_ms, order_id):
        with self.db:
            count = self.db.execute('UPDATE intents SET ref=? WHERE kind=? AND pair=? AND end_ms=? AND ref IS NULL',
                                    (order_id, kind, pair, end_ms)).rowcount
            if count != 1:
                raise OperationalException('C11_INTENT_RECEIPT_CONFLICT')


    def acknowledge_paper_buy(self, pair, plan, clock, depth, order, fill_price):
        stamp = order.order_filled_utc
        actual = self.db.execute('SELECT observed_ask,fill_price FROM c11_paper_buy_precommit '
                                 'WHERE pair=? AND end_ms=? AND reference=?',
                                 (pair,plan.decision_ms,order.order_id)).fetchone()
        if (stamp is None or order.ft_is_open or order.status != 'closed'
                or order.ft_order_side != 'buy' or order.safe_filled != plan.quantity
                or actual is None or fill_price != actual[1] or not order.order_id.startswith('dry_run_buy_')):
            raise OperationalException('C11_PAPER_ENTRY_FILLED_RECEIPT_INVALID')
        filled = int(stamp.timestamp()*1000)
        if filled < plan.decision_ms:
            raise OperationalException('C11_PAPER_ENTRY_FILL_CLOCK_INVALID')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self.db.execute("UPDATE intents SET ref=? WHERE kind='entry' "
                                  "AND pair=? AND end_ms=? AND qty=? AND ref IS NULL",
                                  (order.order_id,pair,plan.decision_ms,plan.quantity))
            if row.rowcount != 1:
                raise OperationalException('C11_ENTRY_INTENT_RECEIPT_CONFLICT')
            self.db.execute('INSERT INTO c11_paper_buy_receipt VALUES (?,?,?,?,?,?,?)',
                            (pair,plan.decision_ms,order.order_id,clock.signal_close,actual[0],fill_price,filled))
            if self.db.execute('DELETE FROM c11_paper_buy_precommit WHERE pair=? AND end_ms=? AND reference=?',
                               (pair,plan.decision_ms,order.order_id)).rowcount!=1:
                raise OperationalException('C11_PAPER_NATIVE_PRECOMMIT_NOT_MATCHED')

    def paper_buy_receipt(self, pair, end, ref):
        return self.db.execute('SELECT signal_price,observed_ask,fill_price,filled_ms '
                               'FROM c11_paper_buy_receipt WHERE pair=? AND end_ms=? AND reference=?',
                               (pair,end,ref)).fetchone()


def plan_paper_market_buy(exchange, pair, facts, slots, buffered_liquidation, depth, quantity_cap):
    # Use current depth, not the historical candle or an earlier best quote.
    # Size conservatively against the most expensive ask needed by the
    # provisional order, then simulate its smaller risk-checked size.
    base = replace(facts, price=depth.asks[0][0])
    proposed = paper_entry(base,slots=slots,buffered_liquidation=buffered_liquidation)
    if proposed is None:
        return None
    cost = depth.market_cost(min(proposed.quantity,quantity_cap))
    if cost is None:
        return None
    basis = replace(facts, price=cost[1])
    limited = paper_entry(basis,slots=slots,buffered_liquidation=buffered_liquidation)
    if limited is None:
        return None
    quantity = min(limited.quantity, proposed.quantity, quantity_cap)
    cost = depth.market_cost(quantity)
    if cost is None:
        return None
    rate = exchange.price_to_precision(pair, cost[0])
    stake = quantity * rate / 5
    stop = ceil_tick(rate * .94, facts.meta['tick'])
    fill_basis = replace(facts, price=rate)
    if (not 0 < stake <= min(facts.free, limited.stake)
            or not 0 < buffered_liquidation(fill_basis,quantity,stake) < stop < rate):
        return None
    return replace(limited,price=rate,quantity=quantity,stake=stake,stop=stop)


class C11NativePaperRunner(C11PreAmountOfflineRunnerV1):
    trim_order_tag = 'EARLY_TWO5_FAIL_RECOVERY_PARTIAL'
    def __init__(self, *args, **kwargs):
        raise OperationalException('C11_MANAGED_RUNTIME_AND_SOURCE_NOT_RELEASED')

    def native_paper_exchange(self):
        return type(self.exchange) is SyntheticExchange

    def execute_entry(self, pair, stake_amount, price=None, *, is_short=False, ordertype=None,
                      enter_tag=None, trade=None, mode='initial', leverage_=None):
        trace = ADMISSION.get()
        if trace is not None and trace['pair'] == pair:
            trace['attempted'] = True
        width = 300_000 if enter_tag in ('c11_nw5', 'c11_supplement') else 900_000
        active_end = (time.time_ns() // 1_000_000 // width) * width
        order_end = active_end
        if trace is not None and trace['pair'] == pair and trace['end'] is not None:
            order_end = trace['end']
        def denied(reason, detail=None):
            if self.config.get('dry_run') is True:
                publish(pair, order_end, 'order', reason, enter_tag)
                if detail is not None:
                    publish_order_detail(pair, order_end, reason, detail, enter_tag)
            return False

        # The parent native method's strategy callbacks can fall back to the
        # proposed stake or a permissive confirm on exception. Check at the
        # runner boundary as well, before it can call Exchange.create_order.
        if (not self.native_paper_exchange() or self.config.get('dry_run') is not True
                or self.config.get('stake_currency') != 'USDT'
                or mode != 'initial' or trade is not None or is_short or ordertype is not None
                or leverage_ is not None or enter_tag not in ('c11_primary','c11_nw5','c11_supplement')):
            return denied('ENTRY_PAPER_ROUTE_GUARD')
        # An analyzed signal belongs to its closed interval. Never ask for
        # the next interval's state on behalf of a cached previous signal.
        if enter_tag == 'c11_primary' and order_end != active_end:
            return denied('ENTRY_CACHED_SIGNAL_NOT_CURRENT')
        first = [None, None]
        token = ORDER_FACT.set(first if enter_tag=='c11_primary' else None)
        try:
            if enter_tag=='c11_nw5':
                facts,features = self.nw5_inputs(pair)
            elif enter_tag=='c11_supplement':
                facts,features = self.supplement_inputs(pair)
            else:
                facts,features = self.entry_inputs(pair)
        finally:
            ORDER_FACT.reset(token)
        if facts is None or features is None or facts.pair != pair:
            return denied(first[0] or ('ENTRY_FACTS_PAIR_MISMATCH' if (
                enter_tag=='c11_primary' and facts is not None and features is not None and facts.pair != pair)
                else 'ENTRY_FACTS_UNAVAILABLE'), first[1])
        order_end = facts.decision_ms
        exchange = self.exchange
        native_market = type(exchange) is C11PaperExchange
        if native_market:
            from runtime_facts import EntryClock
            clock = getattr(self, '_entry_open_clock', None)
            if (type(clock) is not EntryClock or (clock.pair,clock.end_ms,clock.signal_close)
                    != (pair, facts.decision_ms, facts.price)
                    or time.time_ns()//1_000_000 >= clock.valid_until_ms):
                return denied('ENTRY_FACTS_CLOCK_UNAVAILABLE')
            # Signals and sizing reference the proven closed candle; execution
            # later uses a fresh public book without a price comparison.
            price = facts.price
        else:
            if price is None:
                price = exchange.get_rate(pair, side='entry', is_short=False, refresh=True)
            if price != facts.price:
                return denied('ENTRY_PRICE_MISMATCH')
        scope = features.get('scope')
        if scope is None or scope.symbol != facts.symbol or scope.end_ms != facts.decision_ms:
            return denied('ENTRY_SCOPE_MISMATCH')
        open_trades = Trade.get_open_trades()
        if (any(t.has_open_orders or t.is_short or t.leverage != 5 for t in open_trades)
                or {t.pair: (t.amount, t.open_rate, t.initial_stop_loss) for t in open_trades} !=
                   {p.pair: (p.quantity, p.entry, p.initial_stop) for p in facts.incumbent}):
            return denied('ENTRY_POSITION_STATE_CHANGED')
        # A managed analyzed frame already went through this exact original
        # strategy once. Synthetic direct runners still use their own preview.
        primary_already_decided = (trace is not None and trace['pair'] == pair
                                   and trace.get('primary_receipt_accepted') is True)
        if (enter_tag == 'c11_primary' and not primary_already_decided
                and self.strategy.preview_primary(**features).state != 'PRIMARY_SIGNAL_ONLY'):
            return denied('ENTRY_PRIMARY_RECHECK_DENIED')
        if enter_tag=='c11_nw5' and (len(open_trades)>=2 or not self.entry_journal.nw5_bound(
                pair,facts.decision_ms,self.entry_journal.pending_nw5)):
            return denied('ENTRY_NW5_ROUTE_NOT_BOUND')
        if enter_tag=='c11_supplement' and (self.entry_journal.pending_sweep is None or open_trades):
            return denied('ENTRY_SUPPLEMENT_NOT_AVAILABLE')
        stage = 'ENTRY_PLAN_REFERENCE_ERROR'
        try:
            # Original strategy/account sizing uses the exact signal basis.
            # Freqtrade alone obtains the execution observation and reports
            # the completed market price; C11 does not forecast a price.
            plan = paper_entry(facts, slots=self.slots, buffered_liquidation=self.buffered_liquidation)
        except (ValueError, ArithmeticError, TypeError, KeyError, AssertionError) as exc:
            # Expose only reviewed reason codes; native exceptions can
            # include requests or other fields unsuitable for diagnostics.
            known={
              ('MAINTENANCE_TIER_UNKNOWN',):'ENTRY_PLAN_MAINTENANCE_TIER_UNKNOWN',
              ('MAINTENANCE_TIER_REPRESENTATION_CONFLICT',):'ENTRY_PLAN_MAINTENANCE_TIER_CONFLICT',
            }
            return denied(known.get(exc.args,stage) if type(exc) is ValueError and len(exc.args)==1
                          and type(exc.args[0]) is str else stage)
        if plan is None:
            return denied('ENTRY_SIZING_OR_RISK_PLAN_REFUSED')
        self.strategy.entry_plan = plan
        def native_witness(order):
            self.entry_journal.prepare_paper_buy(pair,plan,clock,None,order,
                observed_ask=guard['observed_ask'],price_tick=facts.meta['tick'])
        try:
            context = (exchange.native_paper_buy(pair,plan.quantity,plan.price,plan.decision_ms,
                       clock.valid_until_ms,witness=native_witness) if native_market else nullcontext())
            with context as guard:
                if not self.entry_journal.reserve('entry', pair, plan.decision_ms, plan.quantity):
                    return denied('ENTRY_RESERVATION_REFUSED')
                native_detail = [None]
                diagnostic_token = NATIVE_ORDER_DETAIL.set(
                    native_detail if native_market and enter_tag == 'c11_primary' else None)
                try:
                    ok = super().execute_entry(pair, plan.stake, price=price, enter_tag=enter_tag)
                except PaperExecutionUnavailable:
                    if guard is None or not guard['started'] or guard['completed']:
                        raise
                    self.entry_journal.release_unsent_paper_buy(pair,plan.decision_ms,plan.quantity)
                    return denied('NATIVE_PAPER_EXECUTION_NO_MARKET_RESPONSE')
                except PaperEntryQuoteRefused:
                    if guard is None or guard['started']:
                        raise
                    self.entry_journal.release_unsent_paper_buy(pair,plan.decision_ms,plan.quantity)
                    return denied('ENTRY_PAPER_ASK_NOT_EXECUTABLE')
                finally:
                    NATIVE_ORDER_DETAIL.reset(diagnostic_token)
                if guard is not None and not ok and not guard['started']:
                    self.entry_journal.release_unsent_paper_buy(pair,plan.decision_ms,plan.quantity)
            if ok:
                opened = next(t for t in Trade.get_open_trades() if t.pair == pair)
                expected_stop = ceil_tick(opened.open_rate*.94, facts.meta['tick']) if native_market else plan.stop
                if opened.amount != plan.quantity or opened.stop_loss != expected_stop or len(opened.orders) != 1:
                    raise OperationalException('C11_ENTRY_NATIVE_RECEIPT_DRIFT')
                if native_market:
                    self.entry_journal.acknowledge_paper_buy(pair,plan,clock,None,opened.orders[0],opened.open_rate)
                else:
                    self.entry_journal.acknowledge('entry', pair, plan.decision_ms, opened.orders[0].order_id)
                self.slots.enter(facts.decision_ms, facts.symbol)
            publish(pair, order_end, 'order', 'NATIVE_ORDER_SENT' if ok else 'NATIVE_ORDER_NOT_ACCEPTED', enter_tag)
            if not ok and native_market and enter_tag == 'c11_primary':
                detail = native_detail[0] or (
                    'NATIVE_PARENT_FALSE_AFTER_RESPONSE' if guard['completed'] else
                    'NATIVE_PARENT_FALSE_ORDER_STARTED' if guard['started'] else
                    'NATIVE_PARENT_FALSE_BEFORE_ORDER')
                publish_order_detail(pair, order_end, 'NATIVE_ORDER_NOT_ACCEPTED', detail, enter_tag)
            return ok
        finally:
            self.strategy.entry_plan = None

    def get_valid_enter_price_and_stake(self, pair, price, stake_amount, trade_side, entry_tag, trade, mode,
                                        leverage_):
        rate, stake, leverage = super().get_valid_enter_price_and_stake(
            pair, price, stake_amount, trade_side, entry_tag, trade, mode, leverage_)
        plan = self.strategy.entry_plan
        if plan is None:
            detail = 'NATIVE_STAKE_PLAN_MISSING'
        elif rate != plan.price:
            detail = 'NATIVE_STAKE_RATE_MISMATCH'
        elif stake != plan.stake:
            detail = 'NATIVE_STAKE_ENGINE_ZERO' if not stake else 'NATIVE_STAKE_AMOUNT_MISMATCH'
        elif leverage != 5:
            detail = 'NATIVE_STAKE_LEVERAGE_MISMATCH'
        elif self.exchange.amount_to_contract_precision(pair, (stake / rate) * leverage) != plan.quantity:
            detail = 'NATIVE_STAKE_CONTRACT_PRECISION_MISMATCH'
        else:
            return rate, stake, leverage
        mark_native_order_detail(detail)
        return rate, 0., leverage


    def execute_trade_exit(self, trade, limit, exit_check, *, exit_tag=None, **kwargs):
        if exit_check.exit_type is not ExitType.PARTIAL_EXIT:
            return super().execute_trade_exit(trade, limit, exit_check, exit_tag=exit_tag, **kwargs)

        pending = getattr(self.strategy, 'pending_trim', None)
        if (pending is None or exit_tag != self.trim_order_tag or pending[0] != trade.id
                or kwargs.get('sub_trade_amt') != pending[3]):
            return False
        self.strategy.pending_trim = None
        accepted = self.submit_partial(trade, limit, exit_check, exit_tag=exit_tag, **kwargs)
        if accepted:
            matching = [o for o in trade.orders if o.ft_order_tag == self.trim_order_tag]
            if len(matching) != 1 or matching[0].safe_amount != pending[3]:
                raise OperationalException('C11_TRIM_NATIVE_RECEIPT_DRIFT')
            self.entry_journal.acknowledge('trim', pending[1], pending[2], matching[0].order_id)
        return accepted


    def submit_partial(self, trade, limit, exit_check, *, exit_tag, **kwargs):
        return super().execute_trade_exit(trade, limit, exit_check, exit_tag=exit_tag, **kwargs)
