"""C11 native paper policy. The archived decisions remain the only order rules."""
from decimal import Decimal
import logging
import math
import sqlite3
import time
from types import SimpleNamespace

import numpy as np
from ccxt import BaseError
from freqtrade.persistence import Trade

from bridge_protocol import Refused, need
from entry_verdict_receipt import ADMISSION, ORDER_FACT, identity, mark_primary, unavailable_order_fact
from campaign_journal import CampaignJournal
from causal_bars import CausalBars, FIVE, HOUR, MINUTE, QUARTER
from c11_native_rules import EntryFacts, PositionFacts
from native_candles import NativeCandles
from feature_warmup import readiness
from primary_coverage_gate import NativePrimaryHandoff,native_primary_read
from structure40 import use as structure40
from runtime_facts import EntryClock, ExitClock, NativeEvidence

_LOG = logging.getLogger(__name__)
_KNOWN_EVIDENCE_CODES = frozenset((
    'C11_CLOSED_CANDLE_CHANGED', 'C11_CANDLE_CAUSAL_ROW', 'C11_CANDLE_RANGE_CAP',
    'C11_PUBLIC_KLINE_SCOPE', 'C11_PUBLIC_KLINE_RESPONSE', 'C11_PUBLIC_KLINE_CLOCK',
    'C11_PUBLIC_KLINE_ORDER', 'C11_PRIMARY_OWNER_PUBLIC_PENDING',
))

INPUT_ERRORS = (Refused, BaseError, OSError, ArithmeticError, AssertionError, AttributeError, KeyError, TypeError, ValueError)


def evidence_error_category(error):
    if isinstance(error, sqlite3.Error):
        return 'SQLITE'
    if isinstance(error, Refused):
        code = error.args[0] if len(error.args) == 1 else None
        return code if type(code) is str and code in _KNOWN_EVIDENCE_CODES else 'VALIDATION'
    if isinstance(error, (BaseError, OSError)):
        return 'TRANSPORT'
    return 'INPUT_SHAPE_OR_COMPUTATION'


def log_evidence_error(stage, pair, end, error):
    key = identity(pair, end, QUARTER)
    _LOG.warning('%s symbol=%s end_ms=%d category=%s',
                 stage, key[0] if key else 'UNKNOWN', end, evidence_error_category(error))


def market_meta(exchange, pair):
    market = exchange.markets[pair]
    need(market['symbol'] == pair and market['active'] is True and market['linear'] is True
         and market['swap'] is True and market['settle'] == market['quote'] == 'USDT'
         and market['contractSize'] == 1, 'C11_NATIVE_MARKET_CONTRACT')
    filters = {}
    for row in market['info']['filters']:
        key = row['filterType']
        need(key not in filters, 'C11_NATIVE_MARKET_FILTER_DUPLICATE')
        filters[key] = row
    lot = filters['LOT_SIZE']
    mlot = filters['MARKET_LOT_SIZE']
    need(Decimal(lot['stepSize']) == Decimal(mlot['stepSize']), 'C11_NATIVE_LOT_STEP_DRIFT')
    min_qty = max(float(lot['minQty']), float(mlot['minQty']))
    max_qty = min(float(lot['maxQty']), float(mlot['maxQty']))
    out = dict(lot=float(lot['stepSize']), tick=float(filters['PRICE_FILTER']['tickSize']),
               minqty=min_qty, maxqty=max_qty, minnotional=float(filters['MIN_NOTIONAL']['notional']),
               maxcost=float(market['limits']['cost']['max'] or 'inf'))
    need(all(math.isfinite(out[k]) and out[k] > 0 for k in ('lot', 'tick', 'minqty', 'maxqty', 'minnotional'))
         and min_qty <= max_qty and out['maxcost'] > 0, 'C11_NATIVE_MARKET_FILTER')
    tiers = tuple(exchange._leverage_tiers[pair])
    return out, tiers


def archived_half(store, symbol, end, as_of, close):
    last = end // QUARTER * QUARTER
    start = last - 3*QUARTER
    rows = store.range(symbol, FIVE, start, last, as_of)
    quarters = store.range(symbol, QUARTER, start, last, as_of)
    complete = len(rows)==9 and len(quarters)==3 and all(row.quote>0 for row in rows)
    if not complete or tuple(rows[i].close for i in (2, 5, 8)) != tuple(row.close for row in quarters):
        # Different valid venue snapshots may disagree by a tick. Recompute
        # all three grouping inputs on one already admitted, timely 1m basis.
        # Do not patch venue rows or invent volume when that basis is missing.
        from closed_minute_basis import project_closed_minutes
        rows = project_closed_minutes(store, symbol, FIVE, start, last, as_of)
        if not rows or len(rows)!=9 or any(row.quote<=0 for row in rows):
            return None
    closes = tuple(rows[i].close for i in (2, 5, 8))
    a, b, c = closes
    x, y, z = np.asarray([row.quote for row in rows], float).reshape(3, 3).sum(axis=1)
    return bool(a < b < c and x > y > z and close >= c)


class StandalonePolicy:
    def __init__(self, root, *, facts=None):
        self.bars = CausalBars(root / 'causal-candles.sqlite')
        self.slots = CampaignJournal(root / 'intents.sqlite',primary_quote=self.primary_slot_quote)
        self.candles = NativeCandles(self.bars)
        self.facts = NativeEvidence(self, market_meta) if facts is None else facts

    def primary_slot_quote(self, symbol, end):
        """Read both original closed turnover buckets, scoped to their receipts."""
        now=time.time_ns()//1_000_000
        if type(end) is not int or end%FIVE or not end<=now<end+MINUTE:
            return None
        closed=end//QUARTER*QUARTER
        if closed<2*QUARTER:
            return None
        left=closed-2*QUARTER
        try:
            # The frozen reference sums the six exact 5m closes. A whole
            # proven 15m pair is the original native alternate source.
            fives=self.bars.range(symbol,FIVE,left,closed,now)
            if fives:
                if any(not math.isfinite(r.quote) or r.quote<0 for r in fives):
                    return None
                prev,current=sum(r.quote for r in fives[:3]),sum(r.quote for r in fives[3:])
            else:
                quarters=self.bars.range(symbol,QUARTER,left,closed,now)
                if not quarters or any(not math.isfinite(r.quote) or r.quote<0 for r in quarters):
                    return None
                prev,current=(r.quote for r in quarters)
        except (sqlite3.Error,Refused):
            return None
        if not (math.isfinite(prev) and math.isfinite(current)):
            return None
        return dict(previous=prev,current=current,previous_end=closed-QUARTER,current_end=closed)

    def reconcile_restart(self, bot):
        need(bot.config['dry_run'] is True and bot.native_paper_exchange(), 'C11_RESTART_PAPER_BOUNDARY')
        # Existing native protection remains available when admission freezes.
        return self.slots.reconcile(Trade.get_trades().all())

    def primary_inputs(self, bot, pair, candidate):
        now = time.time_ns() // 1_000_000
        end = now // QUARTER * QUARTER
        trace = ADMISSION.get()
        if (ORDER_FACT.get() is not None and trace is not None and trace['pair'] == pair
                and trace['end'] is not None and trace['end'] != end):
            # The boundary may move between the runner check and this read.
            # Do not let that old order attempt mutate this interval's input.
            return unavailable_order_fact('ENTRY_CACHED_SIGNAL_NOT_CURRENT')
        handoff=getattr(bot,'_c11_native_primary_handoff',None)
        late=now>=end+MINUTE
        if late and (type(handoff) is not NativePrimaryHandoff or bot.config.get('dry_run') is not True
                or not bot.native_paper_exchange()):
            return None
        stage = 'NATIVE_EVIDENCE_HANDOFF_ERROR'
        try:
            # This single validated read records typed denial evidence for the
            # native owner's neutral-only renewal. A separate expiry check
            # here would hide the precise reason before the read can record it.
            primary,state=native_primary_read(handoff,bot,self,pair,candidate,end,INPUT_ERRORS,readiness)
            if primary is None or state is None:
                mark_primary('NATIVE_READY_HANDOFF_UNAVAILABLE')
                return None
            expiry=handoff.active.expires_ms if late else end+MINUTE
            now=time.time_ns()//1_000_000
            if now>=expiry or not self.slots.ready:
                mark_primary('NATIVE_READ_SCOPE_EXPIRED' if now>=expiry else 'NATIVE_JOURNAL_NOT_READY')
                return None
            stage = 'NATIVE_EVIDENCE_FEATURE_INPUT_ERROR'
            clock=dict(valid_until_ms=expiry) if late else {}
            features=self.bars.inputs(candidate.symbol,end,now,primary=primary,state=state,**clock)
            if features and not late:
                try:
                    self.candles.update_entry_hour(bot,candidate.symbol,end)
                except INPUT_ERRORS+(sqlite3.Error,) as error:
                    # Optional quote-volume diagnostics do not affect sizing.
                    log_evidence_error('C11_ENTRY_HOUR_CONTEXT_ERROR', pair, end, error)
            stage = 'NATIVE_EVIDENCE_SCOPE_ERROR'
            if late and handoff.validated_expiry(pair,candidate,end)!=expiry:
                mark_primary('NATIVE_READ_SCOPE_EXPIRED')
                return None
            if time.time_ns()//1_000_000<expiry:
                return features
            mark_primary('NATIVE_READ_SCOPE_EXPIRED')
            return None
        except INPUT_ERRORS+(sqlite3.Error,) as error:
            log_evidence_error(stage, pair, end, error)
            mark_primary(stage)
            return None

    def entry_facts(self, bot, pair, features, *, entry_clock=None):
        scope = features['scope']
        end, symbol = scope.end_ms, scope.symbol
        now = time.time_ns() // 1_000_000
        if not self.slots.ready:
            return unavailable_order_fact('ENTRY_FACTS_JOURNAL_NOT_READY')
        try:
            clock = entry_clock or self.facts.entry_clock(bot, pair, end, features['valid_until_ms'])
            if (type(clock) is not EntryClock or (clock.pair, clock.end_ms) != (pair, end)
                    or not end <= now < min(features['valid_until_ms'], clock.valid_until_ms)
                    or not math.isfinite(clock.signal_close) or clock.signal_close <= 0
                    or clock.atr_entry_source_known is not True):
                return unavailable_order_fact('ENTRY_FACTS_CLOCK_UNAVAILABLE')
            before = (end-1)//QUARTER*QUARTER
            structure = self.bars.range(symbol, MINUTE, before-QUARTER, end, now)
            if not structure:
                return unavailable_order_fact('ENTRY_FACTS_STRUCTURE_UNAVAILABLE')
            # These quote-only windows may be observed but cannot veto sizing.
            five_quote, hour_quote = None, None
            try:
                m5 = self.bars.range(symbol, FIVE, end-FIVE, end, now)
                hour = end//HOUR*HOUR
                h1 = self.bars.range(symbol, HOUR, hour-HOUR, hour, now)
                five_quote = m5[0].quote if m5 else None
                hour_quote = h1[0].quote if h1 else None
                if hour_quote is None and now >= end + MINUTE:
                    from closed_minute_basis import project_closed_minutes
                    quarters = project_closed_minutes(self.bars, symbol, QUARTER, hour-HOUR, hour, now)
                    if quarters:
                        hour_quote = math.fsum(row.quote for row in quarters)
            except INPUT_ERRORS + (sqlite3.Error,):
                pass
            close = structure[-1].close
            # Archived entry uses the same-E close as the basis for STRUCT40.
            # The simulated execution quote is independent of that signal basis.
            rule, _ = structure40(end, len(structure)-1, np.asarray([b.open_ms+MINUTE for b in structure]),
                                  np.asarray([(b.op,b.high,b.low,b.close) for b in structure]), close)
            half = archived_half(self.bars, symbol, end, now, close)
            if rule == 'UNKNOWN_RANGE':
                return unavailable_order_fact('ENTRY_FACTS_STRUCTURE_UNKNOWN')
            if half is None:
                return unavailable_order_fact('ENTRY_FACTS_ARCHIVE_HALF_UNAVAILABLE')
            meta, tiers = market_meta(bot.exchange, pair)
            trades = tuple(Trade.get_open_trades())
            positions = []
            for trade in trades:
                state = self.facts.position_state(bot, trade, end)
                if type(state) is not PositionFacts:
                    return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_UNAVAILABLE','INCUMBENT_POSITION_TYPE_UNAVAILABLE')
                if not state.valid():
                    return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_UNAVAILABLE','INCUMBENT_POSITION_FACTS_INVALID')
                if (state.pair, state.quantity, state.entry, state.initial_stop, state.funding) != (
                    trade.pair, trade.amount, trade.open_rate, trade.initial_stop_loss, trade.funding_fees):
                    return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_UNAVAILABLE','INCUMBENT_POSITION_NATIVE_BINDING_MISMATCH')
                positions.append(state)
            bot._entry_open_clock = clock
            wallet = bot.wallets.get_total_stake_amount()
            free = bot.wallets.get_available_stake_amount()
            return EntryFacts(pair, symbol, end, clock.signal_close, wallet, free, five_quote,
                              hour_quote, meta, tiers, tuple(positions), rule == 'STRUCT40', half, True)
        except INPUT_ERRORS:
            return unavailable_order_fact('ENTRY_FACTS_EVIDENCE_ERROR')

    def partial_facts(self, bot, trade):
        if not bot.native_paper_exchange():
            return None
        try:
            clock = self.facts.exit_clock(bot, trade)
            now = time.time_ns() // 1_000_000
            if (type(clock) is not ExitClock or clock.trade_id != trade.id
                    or not clock.entered_ms <= int(trade.open_date_utc.timestamp()*1000) < clock.entered_ms+MINUTE
                    or not clock.decided_ms <= now < min(clock.valid_until_ms, clock.decided_ms + MINUTE)
                    or clock.senior_clear is not True or clock.stress is not False
                    or not math.isfinite(clock.observed_open) or clock.observed_open <= 0):
                return None
            symbol = bot.exchange.markets[trade.pair]['id']
            bars = self.bars.range(symbol, MINUTE, clock.decided_ms-10*MINUTE, clock.decided_ms, now)
            if not bars:
                self.candles.query(bot, symbol, MINUTE, clock.decided_ms-10*MINUTE, clock.decided_ms, 10)
                now = time.time_ns() // 1_000_000
                bars = self.bars.range(symbol, MINUTE, clock.decided_ms-10*MINUTE, clock.decided_ms, now)
            if not bars or now >= min(clock.valid_until_ms, clock.decided_ms + MINUTE):
                return None
            meta, _ = market_meta(bot.exchange, trade.pair)
            return SimpleNamespace(
                campaign=bot.campaign(trade), entered=clock.entered_ms, decided=clock.decided_ms,
                open_end=clock.decided_ms + MINUTE, observed_open=clock.observed_open,
                deadline_ms=clock.valid_until_ms, buffer=clock.buffer,
                lot=meta['lot'], tick=meta['tick'], min_qty=meta['minqty'], min_notional=meta['minnotional'],
                senior_clear=True, stress=False,
                rows=tuple((b.open_ms+MINUTE,b.op,b.high,b.low,b.close) for b in bars),
            )
        except INPUT_ERRORS:
            return None

    def partial_units(self, bot, trade, stake):
        from freqtrade.util import FtPrecise
        amount = abs(float(FtPrecise(stake) * FtPrecise(trade.amount) / FtPrecise(trade.stake_amount)))
        return bot.exchange.amount_to_contract_precision(trade.pair, amount)


def build_policy(root):
    return StandalonePolicy(root)


def require_release_facts():
    # Native early protection is implemented. Full C11 has independent
    # supplemental, maturity and post-early state routes still unreleased.
    raise Refused('C11_ARCHIVED_FULL_POLICY_ROUTES_UNRELEASED')
