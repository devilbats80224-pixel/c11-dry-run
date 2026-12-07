"""Durable, causal holding evidence for the native C11 paper exit dispatcher."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import math
import sqlite3
import time
from types import SimpleNamespace

import numpy as np
from ccxt import BaseError

from archived_early2 import evaluate
from archived_routes import MatureState, advance_mature, contour_exit, queued_exit
from atr_component import ATRState, ceil_tick, close_update, initial
from bridge_protocol import Refused, need
from causal_bars import FIVE, HOUR, MINUTE, QUARTER
from entry_verdict_receipt import unavailable_order_fact
from firstproof import should_exit
from guard_state_v2 import Guard
from hour_stage import transport
from loss_state_v2 import State as Loss
from native_protection import wall_ms
from policy_snapshot import Bar, Published, State

SCHEMA = 'c11-causal-holding-v1'
EARLY2 = 'EARLY2_QUOTE_BREAK_NEXT_OPEN'
ATR_GAP = 'ORIGINAL_ARMED_TRAIL_GAP'
ATR_TOUCH = 'ORIGINAL_ARMED_TRAIL_INTRABAR'
HOUR_GAP = 'HOUR_PASS_STAGE_GAP'
HOUR_TOUCH = 'HOUR_PASS_STAGE_INTRABAR'
WEAK_STATUSES = frozenset(('KNOWN_TRUE_QUOTE', 'KNOWN_FALSE_PRICE', 'KNOWN_FALSE_HIGH',
                           'KNOWN_FALSE_OI', 'UNKNOWN_REQUIRED_QUANTITY',
                           'NO_CONFIRMED_QUOTE_ORIGINAL_CVD_UNKNOWN'))


@dataclass(frozen=True)
class Holding:
    old: State
    atr: ATRState
    mature: MatureState
    peak_close: float
    weak_run: int = 0
    weak_pending: bool = False
    early2_pending: bool = False
    blocked: str | None = None

    @classmethod
    def start(cls, entered, price, hard):
        old = State(entry=price, hard_stop=hard, entry_E=entered, last_E=entered)
        atr = initial(price)
        atr = replace(atr, guard=replace(atr.guard, loss=replace(atr.guard.loss, sl=hard)), last_E=entered)
        return cls(old, atr, MatureState(), price)

    @classmethod
    def restore(cls, payload):
        data = json.loads(payload)
        need(data.pop('schema') == SCHEMA, 'C11_HOLDING_SCHEMA')
        data['old'] = State(**data['old'])
        spec = data['atr']
        guard = spec['guard']
        guard['loss'] = Loss(**guard['loss'])
        spec['guard'] = Guard(**guard)
        data['atr'] = ATRState(**spec)
        data['mature'] = MatureState(**data['mature'])
        return cls(**data)

    def pack(self):
        return json.dumps(dict(schema=SCHEMA, **asdict(self)), sort_keys=True, allow_nan=False)

    def queue(self):
        return queued_exit(weak=self.weak_pending, mature=self.mature.queued,
                           early2=self.early2_pending, lowerhigh=self.mature.lowerhigh)

    def floor(self):
        return max(self.old.hard_stop, self.old.passed_stage,
                   self.atr.published if self.atr.guard.loss.author_armed else 0.)


@dataclass(frozen=True)
class FreshTrailTouch:
    close_ms: int
    received_ms: int


@dataclass(frozen=True)
class CausalExitBasis:
    trade_id: int
    pair: str
    entry_ms: int
    active: int
    state: Holding
    previous_close: float | None
    prior_highs: tuple
    fresh_trail_touch: FreshTrailTouch | None = None


def contour_context(store, symbol, active, now):
    last = store.range(symbol, MINUTE, active-MINUTE, active, now)
    quarter = active//QUARTER*QUARTER
    highs = store.range(symbol, MINUTE, quarter-30*MINUTE, quarter, now)
    return (last[-1].close if last else None,
            tuple((r.open_ms+MINUTE,r.high) for r in highs))


def contour_choice(state, active, previous, highs, opening, observed, original):
    if previous is None or state.old.pending or state.atr.pending:
        return None
    return contour_exit(end=active+MINUTE, state=state.mature, queued=bool(state.queue()),
                        previous_close=previous, previous_highs=highs, older_floor=state.floor(),
                        opening=opening, observed=observed, original=original)


def stop_reason(state, gap):
    active_atr = state.atr.published if state.atr.guard.loss.author_armed else 0.
    return ((ATR_GAP if gap else ATR_TOUCH) if active_atr>=state.old.passed_stage
            and active_atr>state.old.hard_stop else (HOUR_GAP if gap else HOUR_TOUCH))


def live_choice(basis, opening, bid):
    """Select the archived reason from market observations and prior publications."""
    state = basis.state
    floor = state.floor()
    if (state.blocked or state.old.pending or state.atr.pending
            or opening <= state.old.hard_stop or bid <= state.old.hard_stop):
        return None
    if opening<=floor:
        return stop_reason(state,True),opening
    queued=state.queue()
    if queued:
        return queued,opening
    original=None
    if bid<=floor:
        original=dict(why=stop_reason(state,False),clock='INTRABAR_IDEAL',price=floor)
    if (state.mature.line>floor and bid<=state.mature.line
            and (basis.previous_close is None or len(basis.prior_highs)!=30)
            and (original is None or original['why']==ATR_TOUCH)):
        return None
    contour=contour_choice(state,basis.active,basis.previous_close,basis.prior_highs,opening,bid,original)
    if contour is not None:
        return contour
    if original is not None:
        return original['why'],floor
    return None


def advance_close(state, bar, *, hour, feature, tick, buffer, supplemental, weak,
                  early2, mature_grid, past_contour):
    """Compare the archived hold sequence without treating prior touches as fills."""
    E=bar.E
    if state.blocked:
        return state
    need(E==state.old.last_E+MINUTE and state.atr.last_E==E-MINUTE,
         'C11_HOLDING_NONCONTIGUOUS')
    if bar.open<=buffer:
        return replace(state,blocked='UNSETTLED_LIQUIDATION_BUFFER')
    old,act=transport('MID_4_6_08_16','INTRA_WEAK',state.old,bar,
        published=Published(original_open_exit=state.queue()),atr=state.atr,hour=hour,original=None)
    orig=None if old.held else dict(why=act['reason'],clock=act['fill_at'],price=act['price'])
    previous,highs=past_contour
    if state.mature.line and not state.queue() and (
            previous is None or (bar.low<=state.mature.line and len(highs)!=30)):
        return None
    contour=contour_choice(state,E-MINUTE,previous,highs,bar.open,bar.low,orig)
    if contour or orig:
        return replace(state,blocked='UNSETTLED_'+(contour[0] if contour else orig['why']))
    if feature is None:
        return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_ORIGINAL_FEATURE_UNAVAILABLE')
    atr,_=close_update(state.atr,E=E,close=bar.close,high=bar.high,atr15=feature['loss_atr15'],
        atr5=feature['guard_atr5'],mult=feature['guard_multiplier'],er=feature['signed_er'],
        previous_er=feature['previous_signed_er'],tick=tick,boundary=buffer,
        source15=feature['source_at15'],source5=feature['source_at5'],source_er=feature['source_at_er'],known=True)
    if atr.pending:
        return replace(state,blocked='UNSETTLED_ORIGINAL_ATR')
    peak=max(state.peak_close,bar.close)
    e2=early2(peak,atr.guard.loss.author_armed)
    if e2 is not None and e2.startswith('UNKNOWN'):
        return None
    pending=e2=='SCHEDULE_NEXT_OPEN'
    clocks,prices=mature_grid
    m=advance_mature(state.mature,E,entry=old.entry,close=bar.close,peak=atr.peak,
                     atr_armed=atr.guard.loss.author_armed,original_pending=atr.pending,
                     previous_gate=state.old.gate,previous_stage=state.old.passed_stage,
                     tick=tick,clock=clocks,prices=prices)
    if m is None:
        return None
    mature,_=m
    status=weak()
    if status=='NOT_SCHEDULED':
        run,weak_pending=state.weak_run,state.weak_pending
    elif status in WEAK_STATUSES:
        run=state.weak_run+1 if status=='KNOWN_TRUE_QUOTE' else 0
        weak_pending=run>=2 or (supplemental and should_exit(old.entry,peak,atr.guard.loss.author_armed,
                    run,run>=2,pending or mature.lowerhigh or old.pending))
    else:
        return None
    old=replace(old,passed_stage=ceil_tick(old.passed_stage,tick) if old.passed_stage else 0.,
                failed_floor=ceil_tick(old.failed_floor,tick) if old.failed_floor else 0.)
    return Holding(old,atr,mature,peak,run,weak_pending,pending)


def expired_early2_context(state,E,now,supplemental):
    early2_clock=(state.old.entry_E+QUARTER-1)//QUARTER*QUARTER+2*QUARTER
    return (not supplemental and E==early2_clock and now>=E+MINUTE
            and not state.queue() and not state.old.pending and not state.atr.pending)


class NativeHoldingEvidence:
    def __init__(self, weak_reader):
        self.weak_reader=weak_reader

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

    def record_entry_sizing(self, bot, trade, basis, as_of):
        # Keep the already verified quarter mark and its protection state together.
        # This is not an exit permission and is never synthesized after the minute.
        if (type(basis) is not CausalExitBasis or basis.active%QUARTER
                or not basis.active<=as_of<basis.active+MINUTE or basis.fresh_trail_touch
                or basis.previous_close is None or not math.isfinite(basis.previous_close)
                or not basis.previous_close>0
                or not self._sizing_clear(basis.state,trade,basis.active)):
            return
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
        except (sqlite3.Error, ValueError):
            # Losing the entry-only cache must not prevent the existing risk exit.
            return

    def entry_sizing(self, bot, trade, end, entered, original_qty, as_of):
        # Current native holdings must still be proven and unchanged. Never
        # rewind the mutable holding cursor, fetch candles, or call the exit path.
        if (end%QUARTER or not end+MINUTE<=as_of<end+QUARTER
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

    def _weak(self,bot,trade,entry,E,deadline):
        return self.weak_reader(bot,trade.pair,trade.open_rate,entry,E,as_of=deadline)

    def _step(self,bot,trade,symbol,state,row,tick,buffer,supplemental,now):
        E=row.open_ms+MINUTE
        # Every input must have been available during the original decision
        # minute. A restarted process may verify a stored prefix but never
        # backdate a new public read or turn a closed-bar touch into a fill.
        deadline=min(now,E+MINUTE-1)
        if row.received_ms>deadline:
            return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_ORIGINAL_MINUTE_LATE')
        store=bot.policy.bars
        features=bot.policy.facts.features
        original=getattr(features,'read_original_clock',None)
        feature=(original(bot,trade.pair,E,deadline) if callable(original)
                 else features.read(bot,trade.pair,E,allow_fetch=False))
        if feature is not None and feature['observed_at_ms']>deadline:
            feature=None
        finish=E//HOUR*HOUR
        hours=store.range(symbol,HOUR,finish-2*HOUR,finish,deadline)
        hour=dict(end_E=finish,available_E=finish,last=hours[-1].quote,previous=hours[-2].quote) if hours else {
            'end_E':None,'available_E':None,'last':None,'previous':None}
        start=E-30*MINUTE
        minutes=store.range(symbol,MINUTE,start,E,deadline)
        context_only=False
        if not minutes and expired_early2_context(state,E,now,supplemental):
            # Recover exactly the missing leading context candle. The last
            # 29 and the decision inputs must belong to the original clock.
            # Do not backdate its receipt or replay any skipped native order.
            original_tail=store.range(symbol,MINUTE,start+MINUTE,E,deadline)
            revised=store.range(symbol,MINUTE,start,E,now)
            if (len(original_tail)==29 and len(revised)==30 and revised[1:]==original_tail
                    and revised[0].received_ms>deadline):
                minutes=revised
                context_only=True
        grid=(tuple(r.open_ms+MINUTE for r in minutes),tuple((r.op,r.high,r.low,r.close) for r in minutes))
        def early2(peak,armed):
            events=store.range(symbol,FIVE,E-30*MINUTE,E,deadline) if E%QUARTER==0 else ()
            closes={r.open_ms+FIVE:r.quote for r in events}
            stamps=np.arange(E-29*MINUTE,E+MINUTE,MINUTE)
            px=np.asarray(grid[1]) if minutes else np.empty((0,4))
            values=np.asarray([closes.get(x,np.nan) for x in stamps])
            ev=evaluate(E,state.old.entry_E,state.old.entry,peak,row.close,armed,px,
                        (values,values,stamps),len(px)-1)
            return ev[0] if ev is not None else None
        past=contour_context(store,symbol,E-MINUTE,deadline)
        result=advance_close(state,Bar(E,row.op,row.high,row.low,row.close),hour=hour,feature=feature,
            tick=tick,buffer=buffer,supplemental=supplemental,weak=lambda:self._weak(
                bot,trade,state.old.entry_E,E,deadline),early2=early2,mature_grid=grid,past_contour=past)
        if not context_only or result is None:
            return result
        if (result.blocked or not result.old.held or result.old.pending or result.atr.pending
                or result.weak_pending or result.mature.queued or result.mature.lowerhigh
                or result.old.hard_stop != state.old.hard_stop or result.floor()<state.floor()):
            return None
        # This one derived next-open flag expired before its authentic
        # context was recorded. Keep the reconstructed state and do not
        # make the missed historical order available to live_choice.
        return replace(result,early2_pending=False)

    def _refresh_current(self,bot,symbol,active,now,*,pair=None):
        store=bot.policy.bars
        # The same held symbol can enter the authenticated candidate queue.
        # Keep the protective hard check and minute acquisition, but let the
        # shared candidate owner publish the 1m-derived 5m/15m projections.
        # Direct wider fallback remains available for held-only symbols.
        owned=False
        lane=getattr(bot,'_c11_owned_data_lane',None)
        if (pair is not None and active%QUARTER==0 and active<=now<active+MINUTE
                and getattr(lane,'yielded',False) is True
                and bot.config.get('dry_run') is True and bot.native_paper_exchange()):
            candidate=bot.feed.candidate(pair)
            owned=(candidate is not None and (candidate.pair,candidate.symbol)==(pair,symbol)
                   and time.monotonic_ns()<candidate.expires_ns and bot.observed_ranked(candidate))
        for width in (MINUTE,FIVE,QUARTER,HOUR):
            if owned and width in (FIVE,QUARTER):
                continue
            if active%width==0 and not store.range(symbol,width,active-width,active,now):
                bot.policy.candles.query(bot,symbol,width,active-width,active,1,contiguous=True)
                now=wall_ms()
                if now>=active+MINUTE:
                    break
        return now

    def _refill_actionable_leading_context(self,bot,symbol,state,now,supplemental):
        # EARLY2 consumes a market-history window, not the campaign's
        # post-fill risk window. Its first context candle can be before
        # the first eligible protection candle, so fetch it independently
        # through the native metered reader before the decision expires.
        E=(state.old.entry_E+QUARTER-1)//QUARTER*QUARTER+2*QUARTER
        start=E-30*MINUTE
        if (supplemental or state.old.last_E>=E or state.queue() or state.old.pending
                or state.atr.pending or state.atr.guard.loss.author_armed
                or state.peak_close>=state.old.entry*1.03
                or not start+MINUTE<=now<E+MINUTE
                or bot.config.get('dry_run') is not True or not bot.native_paper_exchange()):
            return now
        store=bot.policy.bars
        if store.range(symbol,MINUTE,start,start+MINUTE,now):
            return now
        owned=getattr(bot,'_c11_owned_data_lane',None)
        covers=getattr(owned,'covers_native_public',None)
        if callable(covers) and (covers(symbol,MINUTE,start,start+MINUTE,1)
                or (E<=now and any(covers(symbol,MINUTE,E-count*MINUTE,E,count) for count in (30,45)))):
            # The candidate owner is already acquiring this same minute.
            # Its eventual canonical receipt remains the source of truth.
            return now
        try:
            bot.policy.candles.query(bot,symbol,MINUTE,start,start+MINUTE,1,contiguous=True)
        except (Refused,BaseError,OSError):
            # Optional advance acquisition must not block the current held
            # risk cycle when the native source is unavailable. No fake bar.
            pass
        return wall_ms()

    def _refill_expired_leading_context(self,bot,symbol,state,now,supplemental):
        E=state.old.last_E+MINUTE
        if (bot.config.get('dry_run') is not True or not bot.native_paper_exchange()
                or not expired_early2_context(state,E,now,supplemental)):
            return now
        store=bot.policy.bars
        start=E-30*MINUTE
        if (store.range(symbol,MINUTE,start,start+MINUTE,now)
                or len(store.range(symbol,MINUTE,start+MINUTE,E,E+MINUTE-1))!=29):
            return now
        # The same native public reader charges normal capacity and writes
        # its actual receipt time. Ask for the one known leading input;
        # never create an order or rewrite the established causal input.
        bot.policy.candles.query(bot,symbol,MINUTE,start,start+MINUTE,1,contiguous=True)
        return wall_ms()

    def read(self,bot,trade,active):
        from c11_native_rules import archived_buffered_liquidation
        facts=bot.policy.facts
        campaign=facts.campaign_entry(trade)
        if campaign is None or active<campaign[0]:
            return None
        entered,qty=campaign
        first_open=facts.risk_replay_start(trade,entered)
        if active<first_open:
            return None
        if not bot.entry_journal.confirmed_holding(trade,entered,qty,wall_ms()):
            return None
        store=bot.policy.bars
        symbol=bot.exchange.markets[trade.pair]['id']
        meta,tiers=facts.market_meta(bot.exchange,trade.pair)
        hard=trade.initial_stop_loss
        buffer=archived_buffered_liquidation(SimpleNamespace(price=trade.open_rate,tiers=tiers,meta=meta),
                                             qty,qty*trade.open_rate/5)
        if not 0<buffer<hard<trade.open_rate:
            return None
        supp=bot.entry_journal.supplement_episode(trade)
        reference=[o.order_id for o in trade.orders if o.ft_order_side=='buy']
        if len(reference)!=1:
            return None
        binding=sha256(json.dumps([trade.id,trade.pair,reference[0],entered,qty,
            trade.open_rate,hard,buffer,meta['tick'],supp],allow_nan=False).encode()).hexdigest()
        db=store.db
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS c11_holding '
                       '(trade_id INTEGER PRIMARY KEY,binding TEXT NOT NULL,payload TEXT NOT NULL)')
        if first_open!=entered:
            binding=sha256(f'{binding}:post-fill:{first_open}'.encode()).hexdigest()
        saved=db.execute('SELECT binding,payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()
        if saved is not None and saved[0]!=binding:
            return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_HOLDING_BINDING_MISMATCH')
        state=Holding.restore(saved[1]) if saved else Holding.start(entered,trade.open_rate,hard)
        if not saved and first_open!=entered:
            state=replace(state, old=replace(state.old,last_E=first_open),
                          atr=replace(state.atr,last_E=first_open))
        if state.blocked:
            return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_PRIOR_EXIT_UNSETTLED')
        if state.old.last_E>active:
            return None
        now=wall_ms()
        now=self._refill_actionable_leading_context(bot,symbol,state,now,supp is not None)
        if state.old.last_E<active:
            first=state.old.last_E
            # Only fill the new current minute using guarded native data. An
            # older unsampled gap stays blocked even if the API can backfill it.
            now=self._refresh_current(bot,symbol,active,now,pair=trade.pair)
            now=self._refill_expired_leading_context(bot,symbol,state,now,supp is not None)
            count=min(30,(active-first)//MINUTE)
            rows=store.range(symbol,MINUTE,first,first+count*MINUTE,now)
            for row in rows:
                if (row.open_ms==entered and row.op!=trade.open_rate
                        and not facts._paper_fill_uses_executable_quote(trade)):
                    return None
                next_state=self._step(bot,trade,symbol,state,row,meta['tick'],buffer,supp is not None,now)
                if next_state is None:
                    break
                # A touch in the just-closed bar can first be proven after
                # close. Carry only that authenticated observation into its
                # current decision minute; price comes from native execution.
                # Historical unsettled state remains audit-only, never a sell.
                current=wall_ms()
                if (next_state.blocked=='UNSETTLED_'+ATR_TOUCH
                        and row.open_ms+MINUTE==active
                        and active<=row.received_ms<=current<active+MINUTE
                        and bot.config.get('dry_run') is True and bot.native_paper_exchange()):
                    return CausalExitBasis(trade.id,trade.pair,entered,active,state,None,(),
                                           FreshTrailTouch(active,row.received_ms))
                state=next_state
                if state.blocked:
                    break
            if state.old.last_E!=first or state.blocked:
                with db:
                    db.execute('INSERT INTO c11_holding VALUES (?,?,?) ON CONFLICT(trade_id) '
                               'DO UPDATE SET payload=excluded.payload WHERE c11_holding.binding=excluded.binding',
                               (trade.id,binding,state.pack()))
        if state.blocked:
            return unavailable_order_fact('ENTRY_FACTS_INCUMBENT_PRIOR_EXIT_UNSETTLED')
        if state.old.last_E!=active or wall_ms()>=active+MINUTE:
            return None
        previous,highs=contour_context(store,symbol,active,wall_ms())
        return CausalExitBasis(trade.id,trade.pair,entered,active,state,previous,highs)
