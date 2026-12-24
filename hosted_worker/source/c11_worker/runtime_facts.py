"""Bind exact supported C11 clocks to the native paper campaign."""
from dataclasses import dataclass
from contextvars import ContextVar
import json
import math
import sqlite3
from types import SimpleNamespace

from bridge_protocol import Refused
from causal_bars import HOUR, MINUTE, QUARTER
from causal_exit_basis import CausalExitBasis, Holding
from live_signal_evidence import RuntimeRouteEvidence, owned_priority
from entry_verdict_receipt import unavailable_order_fact
from c11_native_rules import PositionFacts, archived_buffered_liquidation
from no_sqlite_busy import no_sqlite_busy
from paper_holding_continuity import PaperHoldingContinuity
from native_protection import FeatureSpan, active_minute_open, archived_half_window, replay_early, wall_ms


# Observational context only: the shared early replay is also used by exit
# protection and must not label those unrelated calls as an entry denial.
_INCUMBENT_REPLAY=ContextVar('c11_incumbent_replay_detail',default=False)

def incumbent_unavailable(detail):
    return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_UNAVAILABLE',detail)

def _early_unavailable(detail):
    return incumbent_unavailable(detail) if _INCUMBENT_REPLAY.get() else None


@dataclass(frozen=True)
class EntryClock:
    pair: str
    end_ms: int
    signal_close: float
    valid_until_ms: int
    atr_entry_source_known: bool


@dataclass(frozen=True)
class ExitClock:
    trade_id: int
    entered_ms: int
    decided_ms: int
    observed_open: float
    valid_until_ms: int
    buffer: float
    senior_clear: bool
    stress: bool


class PaperSizingRouteEvidence(RuntimeRouteEvidence):
    def __init__(self, observer):
        super().__init__(observer)
        self.holding=PaperHoldingContinuity(self.weak_status)
        self._pending_sizing={}
        self._saved_sizing={}

    def exit(self, bot, trade, current_bar):
        basis=super().exit(bot,trade,current_bar)
        # The protected exit must be able to evaluate the returned basis
        # immediately. Staging is memory-only, without SQLite reads or writes.
        now=wall_ms()
        if (bot.config.get('dry_run') is True and self._usable_sizing_basis(trade,basis,now)
                and self._saved_sizing.get(trade.id)!=basis.active):
            prior=self._pending_sizing.get(trade.id)
            if prior is None or prior[1].active!=basis.active:
                try:
                    self._pending_sizing[trade.id]=(trade,basis,now,self._sizing_trade_identity(trade))
                except (TypeError,ValueError):
                    pass
        return basis

    def flush_entry_sizing_after_protection(self, bot):
        if not self._pending_sizing or bot.config.get('dry_run') is not True:
            return
        now=wall_ms()
        self._saved_sizing={trade_id:end for trade_id,end in self._saved_sizing.items()
                            if end<=now<end+QUARTER}
        db=bot.policy.bars.db
        if db.in_transaction:
            return
        for trade_id,(trade,basis,observed,identity) in tuple(self._pending_sizing.items()):
            if (not basis.active<=wall_ms()<basis.active+MINUTE or not trade.is_open
                    or trade.has_open_orders or trade.is_short):
                self._pending_sizing.pop(trade_id,None)
                continue
            try:
                if self._sizing_trade_identity(trade)!=identity:
                    self._pending_sizing.pop(trade_id,None)
                    continue
                # Optional storage does not inherit the native busy timeout.
                with no_sqlite_busy(db):
                    saved=self.record_entry_sizing(bot,trade,basis,observed)
            except (sqlite3.Error,TypeError,ValueError):
                saved=False
            if saved:
                self._saved_sizing[trade_id]=basis.active
                self._pending_sizing.pop(trade_id,None)

    @staticmethod
    def _sizing_trade_identity(trade):
        return json.dumps([trade.pair, trade.amount, trade.open_rate, trade.initial_stop_loss,
                           trade.funding_fees,
                           [o.order_id for o in trade.orders]],
                          allow_nan=False, separators=(',', ':'))

    @staticmethod
    def _sizing_clear(held, trade, end):
        return (not held.blocked and not held.queue() and not held.old.pending
                and not held.atr.pending and held.old.held
                and (held.old.last_E,held.atr.last_E)==(end,end)
                and held.old.entry==trade.open_rate and held.old.hard_stop==trade.initial_stop_loss)

    def _usable_sizing_basis(self, trade, basis, as_of):
        return (type(basis) is CausalExitBasis and not basis.active%QUARTER
                and basis.active<=as_of<basis.active+MINUTE and not basis.fresh_trail_touch
                and basis.previous_close is not None and math.isfinite(basis.previous_close)
                and basis.previous_close>0 and self._sizing_clear(basis.state,trade,basis.active))

    def record_entry_sizing(self, bot, trade, basis, as_of):
        # Keep the verified mark and protection together, never backdated.
        if not self._usable_sizing_basis(trade,basis,as_of):
            return False
        db=bot.policy.bars.db
        try:
            row=db.execute('SELECT binding,payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()
            if row is None or row[1]!=basis.state.pack():
                return
            with db:
                db.execute('CREATE TABLE IF NOT EXISTS c11_incumbent_entry_close '
                           '(trade_id INTEGER PRIMARY KEY, end_ms INTEGER NOT NULL, binding TEXT NOT NULL, '
                           'identity TEXT NOT NULL, payload TEXT NOT NULL, mark REAL NOT NULL, observed_ms INTEGER NOT NULL)')
                db.execute('INSERT INTO c11_incumbent_entry_close VALUES (?,?,?,?,?,?,?) '
                           'ON CONFLICT(trade_id) DO UPDATE SET end_ms=excluded.end_ms,binding=excluded.binding,'
                           'identity=excluded.identity,payload=excluded.payload,mark=excluded.mark,observed_ms=excluded.observed_ms '
                           'WHERE excluded.end_ms>c11_incumbent_entry_close.end_ms',
                           (trade.id,basis.active,row[0],self._sizing_trade_identity(trade),row[1],basis.previous_close,as_of))
            return True
        except (sqlite3.Error, ValueError):
            # Losing the entry-only cache must not prevent the existing risk exit.
            return

    def entry_sizing(self, bot, trade, end, entered, original_qty, as_of):
        # Current native holdings must still be proven and unchanged. Never
        # rewind the mutable holding cursor, fetch candles, or call the exit path.
        if (bot.config.get('dry_run') is not True or end%QUARTER or not end+MINUTE<=as_of<end+QUARTER
                or not bot.entry_journal.confirmed_holding(trade,entered,original_qty,as_of)):
            return None
        db=bot.policy.bars.db
        try:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                              "AND name='c11_incumbent_entry_close'").fetchone():
                return None
            row=db.execute(
                'SELECT s.binding,s.identity,s.payload,s.mark,h.binding,h.payload,s.observed_ms '
                'FROM c11_incumbent_entry_close s JOIN c11_holding h USING(trade_id) '
                'WHERE s.trade_id=? AND s.end_ms=?',(trade.id,end)).fetchone()
            if (row is None or row[0]!=row[4] or row[1]!=self._sizing_trade_identity(trade)
                    or not end<=row[6]<end+MINUTE):
                return None
            exact, current=Holding.restore(row[2]), Holding.restore(row[5])
            if (not self._sizing_clear(exact,trade,end)
                    or current.old.last_E<end
                    or not self._sizing_clear(current,trade,current.old.last_E)
                    or exact.old.entry_E!=entered or current.old.entry_E!=entered
                    or not math.isfinite(row[3]) or row[3]<=0):
                return None
            return exact,row[3]
        except (sqlite3.Error, ValueError, TypeError, Refused):
            return None

class NativeEvidence:
    def __init__(self, policy, market_meta):
        self.policy, self.market_meta = policy, market_meta
        self.features = FeatureSpan(policy.bars, policy.candles)

    def entry_clock(self, bot, pair, end_ms, valid_until_ms=None):
        if not bot.native_paper_exchange():
            return unavailable_order_fact('ENTRY_FACTS_NOT_PAPER')
        from primary_coverage_gate import NativePrimaryHandoff
        view=getattr(bot,'_c11_native_primary_handoff',None)
        selected_close=None
        if type(view) is NativePrimaryHandoff and view.scoped_warm is not None:
            active=view.resolve(pair,view.scoped_candidate,end_ms)
            if active is None:
                return unavailable_order_fact('ENTRY_FACTS_ATR_SCOPE_UNAVAILABLE')
            material,_=active
            selection=view.scoped_warm
            if material[1]!=selection[0][1][-10:]:
                return unavailable_order_fact('ENTRY_FACTS_ATR_SCOPE_UNAVAILABLE')
            feature=view.scoped_warm_feature
            if feature is None:
                return unavailable_order_fact('ENTRY_FACTS_ATR_SCOPE_UNAVAILABLE')
            selected_close=material[1][-1].close
        elif type(view) is NativePrimaryHandoff and view.scoped_atr is not None:
            if (getattr(bot,'_owned_revisit_no_positions',False) is not True
                    or getattr(bot,'_owned_revisit_reconciled',False) is not True):
                return unavailable_order_fact('ENTRY_FACTS_ATR_SCOPE_UNAVAILABLE')
            feature=view.entry_atr(pair,view.scoped_candidate,end_ms)
        else:
            feature = self.features.read(bot, pair, end_ms)
        if feature is None:
            return unavailable_order_fact('ENTRY_FACTS_ATR_UNAVAILABLE')
        symbol = bot.exchange.markets[pair]['id']
        if selected_close is None:
            close = self.policy.bars.range(symbol, MINUTE, end_ms-MINUTE, end_ms, wall_ms())
            if not close:
                return unavailable_order_fact('ENTRY_FACTS_SIGNAL_CLOSE_UNAVAILABLE')
            selected_close=close[-1].close
        valid = end_ms+MINUTE if valid_until_ms is None else valid_until_ms
        now = wall_ms()
        if not end_ms <= now < valid or feature['observed_at_ms'] > now:
            return unavailable_order_fact('ENTRY_FACTS_CLOCK_NOT_CURRENT')
        # Candle reference and strategy evidence do not consult order-book
        # quantities or compare independently observed market prices.
        return EntryClock(pair,end_ms,selected_close,valid,True)

    def campaign_entry(self, trade):
        rows = self.policy.slots.db.execute(
            "SELECT c.entry_ms,i.qty,i.ref FROM c11_slot_claim c JOIN intents i "
            "ON c.pair=i.pair AND c.entry_ms=i.end_ms WHERE c.pair=? "
            "AND c.close_ms IS NULL AND i.kind='entry' AND i.ref IS NOT NULL", (trade.pair,),
        ).fetchall()
        if len(rows) != 1:
            return None
        end, qty, ref = rows[0]
        if not self.policy.slots.native_entry(trade, ref, qty):
            return None
        order = next(o for o in trade.orders if o.order_id == ref)
        filled = order.order_filled_utc
        if filled is None:
            return None
        fill_ms = int(filled.timestamp()*1000)
        if self._verified_paper_buy(trade,end,ref,fill_ms):
            # Late-but-authorized decisions monitor risk from the actual
            # simulated fill minute, not from before the position existed.
            return fill_ms//MINUTE*MINUTE, qty
        if not end <= fill_ms < end + MINUTE:
            return None
        return end, qty

    def _verified_paper_buy(self,trade,end,ref,fill_ms):
        saved = self.policy.slots.paper_buy_receipt(trade.pair,end,ref)
        return (saved is not None and end <= fill_ms
                and saved[2] == trade.open_rate and saved[3] == fill_ms)

    def _paper_fill_uses_executable_quote(self,trade):
        buy = tuple(o for o in trade.orders if o.ft_order_side=='buy')
        if len(buy)!=1 or buy[0].order_filled_utc is None:
            return False
        fill_ms = int(buy[0].order_filled_utc.timestamp()*1000)
        # Decision clock can precede the verified fill minute. Match the
        # source journal reference, never a candle price or another order.
        decision = self.policy.slots.db.execute("SELECT end_ms FROM intents WHERE kind='entry' "
                     "AND pair=? AND ref=?", (trade.pair,buy[0].order_id)).fetchone()
        return bool(decision and self._verified_paper_buy(trade,decision[0],buy[0].order_id,fill_ms))

    def risk_replay_start(self, trade, entered):
        """Full-bar risk rules must not use the fill minute's pre-fill extrema."""
        if not self._paper_fill_uses_executable_quote(trade):
            return entered
        buy, = (o for o in trade.orders if o.ft_order_side=='buy')
        filled = buy.order_filled_utc
        # Compare the full native timestamp (including a sub-ms remainder).
        fill_us = int(filled.timestamp())*1_000_000 + filled.microsecond
        width_us = MINUTE*1000
        return (fill_us+width_us-1)//width_us*MINUTE

    def _early(self, bot, trade, end, campaign):
        entered, qty = campaign
        first = self.risk_replay_start(trade, entered)
        if not first < end < entered + 15*MINUTE:
            return _early_unavailable('INCUMBENT_EARLY_REPLAY_WINDOW')
        market = bot.exchange.markets[trade.pair]
        symbol = market['id']
        meta, tiers = self.market_meta(bot.exchange, trade.pair)
        stake = qty*trade.open_rate/5
        buffer = archived_buffered_liquidation(SimpleNamespace(price=trade.open_rate, tiers=tiers, meta=meta),
                                                qty, stake)
        if not 0 < buffer < trade.initial_stop_loss < trade.open_rate:
            return _early_unavailable('INCUMBENT_EARLY_BUFFER_BOUNDARY')
        store, candles = self.policy.bars, self.policy.candles
        history = store.range(symbol, MINUTE, first, end, wall_ms())
        if not history:
            candles.query(bot, symbol, MINUTE, first, end, (end-first)//MINUTE, contiguous=True)
            history = store.range(symbol, MINUTE, first, end, wall_ms())
        if not history:
            return _early_unavailable('INCUMBENT_EARLY_MINUTE_HISTORY_UNAVAILABLE')
        if history[0].op != trade.open_rate and not self._paper_fill_uses_executable_quote(trade):
            return _early_unavailable('INCUMBENT_EARLY_FILL_BASIS_MISMATCH')
        features = [self.features.read(bot, trade.pair, row.open_ms+MINUTE) for row in history]

        def hour_evidence(close_ms):
            hour_end = close_ms//HOUR*HOUR
            # In the archived branch this value is inspected only at the first
            # qualifying close. Missing evidence stays unknown inside transport.
            bars = store.range(symbol, HOUR, hour_end-2*HOUR, hour_end, wall_ms())
            if not bars:
                return {'end_E': None, 'available_E': None, 'last': None, 'previous': None}
            return {'end_E': hour_end, 'available_E': hour_end, 'last': bars[-1].quote,
                    'previous': bars[-2].quote}

        replay = replay_early(trade.open_rate, trade.initial_stop_loss, entered, history, features,
                              hour_evidence, meta['tick'], buffer, first_open=first)
        return (replay, history, buffer) if replay else _early_unavailable('INCUMBENT_EARLY_REPLAY_REJECTED')

    def position_state(self, bot, trade, end_ms):
        if not bot.native_paper_exchange():
            return incumbent_unavailable('INCUMBENT_NOT_NATIVE_PAPER')
        if (campaign := self.campaign_entry(trade)) is None:
            return incumbent_unavailable('INCUMBENT_CAMPAIGN_ENTRY_UNBOUND')
        entered, original_quantity = campaign
        if end_ms < entered + 15*MINUTE and trade.amount == original_quantity:
            token=_INCUMBENT_REPLAY.set(True)
            try:
                evidence = self._early(bot, trade, end_ms, campaign)
            finally:
                _INCUMBENT_REPLAY.reset(token)
            if evidence is None:
                return incumbent_unavailable('INCUMBENT_EARLY_REPLAY_UNAVAILABLE')
            (state, atr), history, _ = evidence
            mark = history[-1].close
        else:
            # Once the early subset ends, use the active campaign's real
            # chronological holding evidence, not a restarted early replay.
            if owned_priority(bot,trade)!='NATIVE_HARD_CHECK_ONLY':
                return incumbent_unavailable('INCUMBENT_NATIVE_PRIORITY_NOT_READY')
            as_of=wall_ms()
            if as_of>=end_ms+MINUTE:
                reader=bot.archived_routes.evidence
                if type(reader) is not PaperSizingRouteEvidence:
                    return incumbent_unavailable('INCUMBENT_SIZING_READER_UNAVAILABLE')
                sized=reader.entry_sizing(bot,trade,end_ms,entered,original_quantity,as_of)
                if sized is None:
                    return incumbent_unavailable('INCUMBENT_PRIOR_SIZING_EVIDENCE_UNAVAILABLE')
                held,mark=sized
            else:
                basis = bot.archived_routes.evidence.exit(bot,trade,end_ms)
                if type(basis) is not CausalExitBasis:
                    return incumbent_unavailable('INCUMBENT_CURRENT_EXIT_BASIS_UNAVAILABLE')
                if (basis.trade_id,basis.pair,basis.entry_ms,basis.active)!=(trade.id,trade.pair,entered,end_ms):
                    return incumbent_unavailable('INCUMBENT_CURRENT_EXIT_BASIS_MISMATCH')
                held,mark=basis.state,basis.previous_close
            state,atr = held.old,held.atr
            if held.blocked:return incumbent_unavailable('INCUMBENT_HOLDING_BLOCKED')
            if held.queue():return incumbent_unavailable('INCUMBENT_HOLDING_QUEUE_PENDING')
            if state.pending:return incumbent_unavailable('INCUMBENT_HOLDING_STATE_PENDING')
            if atr.pending:return incumbent_unavailable('INCUMBENT_HOLDING_ATR_PENDING')
            if not state.held:return incumbent_unavailable('INCUMBENT_HOLDING_NOT_HELD')
            if (state.last_E,atr.last_E)!=(end_ms,end_ms):return incumbent_unavailable('INCUMBENT_HOLDING_CLOSE_MISMATCH')
            if state.entry!=trade.open_rate:return incumbent_unavailable('INCUMBENT_HOLDING_ENTRY_MISMATCH')
            if state.hard_stop!=trade.initial_stop_loss:return incumbent_unavailable('INCUMBENT_HOLDING_STOP_MISMATCH')
            if mark is None:
                return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_CURRENT_MARK_UNAVAILABLE')
        result=PositionFacts(trade.pair,trade.amount,trade.open_rate,mark,trade.initial_stop_loss,
                             state.passed_stage,atr.published,atr.guard.loss.author_armed,trade.funding_fees)
        # The frozen entry sizing uses hard/hour/ARM floors. Mature line
        # ranking belongs to the separate exit policy.
        return result if result.valid() else incumbent_unavailable('INCUMBENT_POSITION_FACTS_INVALID')

    def exit_clock(self, bot, trade):
        if (not bot.native_paper_exchange() or (campaign := self.campaign_entry(trade)) is None
                or trade.has_open_orders or trade.amount != campaign[1]):
            return None
        entered, _ = campaign
        decided = archived_half_window(entered)
        if not decided <= wall_ms() < decided + MINUTE:
            return None
        if (evidence := self._early(bot, trade, decided, campaign)) is None:
            return None
        (state, atr), _, buffer = evidence
        if atr.pending or atr.guard.loss.author_armed or state.passed_stage:
            return None
        symbol = bot.exchange.markets[trade.pair]['id']
        opening = active_minute_open(bot.exchange._api, symbol, decided)
        if opening is None or opening[0] <= max(state.hard_stop, buffer):
            return None
        # The only reviewed route here is ideal/no-stress EARLY_TWO5 before
        # any senior state. The staged worker itself has no stress mode knob.
        return ExitClock(trade.id, entered, decided, opening[0], decided+MINUTE, buffer, True, False)
