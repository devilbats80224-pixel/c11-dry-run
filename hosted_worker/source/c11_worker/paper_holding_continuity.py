"""Original-rule, no-action continuity for an expired simulated holding minute."""
from causal_bars import FIVE, HOUR, MINUTE, QUARTER
from causal_exit_basis import CausalExitBasis, Holding, NativeHoldingEvidence, advance_close, contour_context
from paper_held_current_risk_resume import ReviewedHeldResume
from bridge_protocol import Refused
from entry_verdict_receipt import unavailable_order_fact
from native_protection import wall_ms
from policy_snapshot import Bar, Unknown


# Match the native holding reader's bounded prefix on each pass.
GAP_SCAN_MINUTES = 30


class _ResumeReady(Exception):
    def __init__(self,basis):
        self.basis=basis


def holding_open_for_continuity(bot, trade, state):
    return (bot.config.get('dry_run') is True
            and bot.native_paper_exchange() and not trade.has_open_orders
            and state.old.held and not state.blocked and not state.queue()
            and not state.old.pending and not state.atr.pending)


def continuity_allowed(bot, trade, state, end):
    return end % QUARTER and holding_open_for_continuity(bot,trade,state)


def first_missing_span(store, symbol, start, stop, observed):
    """Select one exact missing historical span, excluding the current minute."""
    first=None
    for left in range(start,min(stop,start+GAP_SCAN_MINUTES*MINUTE),MINUTE):
        if store.range(symbol,MINUTE,left,left+MINUTE,observed):
            if first is not None:
                return first,left
        elif first is None:
            first=left
    return (first,min(stop,start+GAP_SCAN_MINUTES*MINUTE)) if first is not None else None


class PaperHoldingContinuity(NativeHoldingEvidence):
    def __init__(self, weak_reader):
        super().__init__(weak_reader)
        self._pending_gap={}
        self._pending_context={}
        self._resume_context=None

    def _step(self, bot, trade, symbol, state, row, tick, buffer, supplemental, now):
        end=row.open_ms+MINUTE
        deadline=min(now,end+MINUTE-1)
        if now < end+MINUTE:
            try:
                return super()._step(bot,trade,symbol,state,row,tick,buffer,supplemental,now)
            except Unknown as exc:
                if (str(exc)!='STRICT_COMPLETED_HOUR_REQUIRED' or supplemental
                        or not holding_open_for_continuity(bot,trade,state)):
                    raise
                # Let the ordinary current protection run first. Request only
                # the missing completed-hour context, with real receipt clocks.
                self._stage_context(trade,symbol,HOUR,end,bot.policy.bars,now,count=2)
                return None
        deny=lambda:unavailable_order_fact('ENTRY_FACTS_INCUMBENT_ORIGINAL_MINUTE_LATE')
        safe=(end<=row.received_ms<=now and not supplemental
              and holding_open_for_continuity(bot,trade,state)
              and row.low>max(buffer,state.floor(),state.mature.line))
        if not safe:
            return (super()._step(bot,trade,symbol,state,row,tick,buffer,supplemental,now)
                    if row.received_ms<=deadline else deny())
        store=bot.policy.bars
        features=store_facts(bot)
        original=getattr(features,'read_original_clock',None)
        warm=getattr(features,'warm',None)
        non_generation=(continuity_allowed(bot,trade,state,end)
                        and age_has_no_weak_sample(state.old.entry_E,end))
        if row.received_ms>deadline and not non_generation and not callable(warm):
            return deny()
        feature=original(bot,trade.pair,end,deadline) if callable(original) else None
        if feature is not None and feature['observed_at_ms']>deadline:
            feature=None
        late_hour_context=False
        if row.received_ms<=deadline and (feature is not None or not callable(warm)):
            try:
                return super()._step(bot,trade,symbol,state,row,tick,buffer,supplemental,now)
            except Unknown as exc:
                if str(exc)!='STRICT_COMPLETED_HOUR_REQUIRED' or not non_generation:
                    raise
                # A timely price and feature are not sufficient if the newly
                # activated one-hour gate never received both original inputs.
                finish=end//HOUR*HOUR
                if len(store.range(symbol,HOUR,finish-2*HOUR,finish,now))!=2:
                    self._stage_context(trade,symbol,HOUR,end,store,now,count=2)
                    return deny()
                late_hour_context=True

        # The late-hour exception is a no-action state proof. Use the original
        # feature and original minute grid; only the two completed hours may
        # come from the independently observed late context.
        strict=feature is not None and non_generation and not late_hour_context
        observed=deadline if strict else now
        if not strict and not late_hour_context:
            # Reconstruct position state only, and only from closed historical
            # public inputs. The next open may not be interpreted as an old
            # executable quote; any old order or uncertainty blocks recovery.
            if (not callable(warm)
                    or end==(state.old.entry_E+QUARTER-1)//QUARTER*QUARTER+2*QUARTER):
                return deny()
            _,feature=warm(bot,trade.pair,end,allow_fetch=False)
            if feature is None or not end//QUARTER*QUARTER<=feature['observed_at_ms']<=now:
                for width in (FIVE,QUARTER):
                    self._stage_context(trade,symbol,width,end,store,now)
                return deny()

        weak='NOT_SCHEDULED'
        if not age_has_no_weak_sample(state.old.entry_E,end):
            # The archived weak route itself returns false on price first.
            # OI is never reconstructed from a current reading of the venue.
            weak=('KNOWN_FALSE_PRICE' if row.close>=trade.open_rate
                  else self._weak(bot,trade,state.old.entry_E,end,observed))
            # None means the route could not read its candle inputs. The
            # original explicit UNKNOWN_REQUIRED_QUANTITY verdict, however,
            # is handled by advance_close itself, not by an added veto here.
            if weak is None:
                return deny()
        finish=end//HOUR*HOUR
        hours=store.range(symbol,HOUR,finish-2*HOUR,finish,observed)
        hour=(dict(end_E=finish,available_E=finish,last=hours[-1].quote,previous=hours[-2].quote)
              if len(hours)==2 else dict(end_E=None,available_E=None,last=None,previous=None))
        clock_for_minutes=deadline if late_hour_context else observed
        minutes=store.range(symbol,MINUTE,end-30*MINUTE,end,clock_for_minutes) if not strict else ()
        grid=(tuple(r.open_ms+MINUTE for r in minutes),
              tuple((r.op,r.high,r.low,r.close) for r in minutes))
        try:
            result=advance_close(state,Bar(end,row.op,row.high,row.low,row.close),hour=hour,feature=feature,
                tick=tick,buffer=buffer,supplemental=False,weak=lambda:weak,
                early2=lambda *_:None,mature_grid=grid,
                past_contour=contour_context(store,symbol,end-MINUTE,clock_for_minutes))
        except Unknown:
            if not strict:
                self._stage_context(trade,symbol,HOUR,end,store,now,count=2)
            return deny()
        if (result is None or result.blocked or not result.old.held
                or result.old.pending or result.atr.pending or result.queue()
                or result.old.hard_stop!=state.old.hard_stop or result.floor()<state.floor()):
            return deny()
        return result

    def _stage_context(self,trade,symbol,width,end,store,now,*,count=1):
        target=end//width*width
        for right in range(target-(count-1)*width,target+width,width):
            if not store.range(symbol,width,right-width,right,now):
                self._pending_context[(trade.id,width,right)]=(trade,symbol,width,right-width,right)

    def _refill_expired_leading_context(self,bot,symbol,state,now,supplemental):
        scope=getattr(bot.policy,'reviewed_held_resume',None)
        if self._resume_context is not None and not supplemental and type(scope) is ReviewedHeldResume:
            trade,active=self._resume_context
            if scope.trade_id==trade.id:
                store=bot.policy.bars
                # Native read reached this hook only after its campaign, fill,
                # stop/buffer, confirmed holding and exact binding checks.
                row=store.db.execute('SELECT binding,payload FROM c11_holding WHERE trade_id=?',
                                     (trade.id,)).fetchone()
                if row is not None and row[1]==state.pack():
                    recovered=scope.apply(bot,trade,symbol,row[0],row[1],active,now)
                    if recovered is not None:
                        previous,highs=contour_context(store,symbol,active,wall_ms())
                        basis=CausalExitBasis(trade.id,trade.pair,recovered.old.entry_E,
                            active,recovered,previous,highs) if wall_ms()<active+MINUTE else None
                        raise _ResumeReady(basis)
        return super()._refill_expired_leading_context(bot,symbol,state,now,supplemental)

    def read(self, bot, trade, active):
        outer=self._resume_context
        self._resume_context=(trade,active)
        try:
            current=super().read(bot,trade,active)
        except _ResumeReady as event:
            return event.basis
        finally:
            self._resume_context=outer
        if current is not None:
            return current
        # This override may fetch one public candle, never alter observed
        # fill identity. The native reader still validates binding and lineage
        # before it calls the projection and before it persists any state.
        store=bot.policy.bars
        row=store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()
        if not row:
            return None
        state=Holding.restore(row[0])
        first=state.old.last_E
        if (first>=active-MINUTE or not holding_open_for_continuity(bot,trade,state)
                or bot.entry_journal.supplement_episode(trade) is not None):
            return None
        symbol=bot.exchange.markets[trade.pair]['id']
        # Retrieving public observations is not replaying the decision. The
        # first old minute may already be present (late) while later minutes
        # are absent. Leave _step's separate no-action proof unchanged.
        span=first_missing_span(store,symbol,first,active-MINUTE,wall_ms())
        if span is not None:
            self._pending_gap[trade.id]=(trade,symbol,*span)
        return None

    def flush_after_protection(self, bot):
        if not self._pending_gap and not self._pending_context:
            return
        # A historical network read cannot precede current protective decisions.
        # A bounded shared refresh remains responsible for transport timeouts.
        pending,self._pending_gap=self._pending_gap,{}
        for trade,symbol,start,end in pending.values():
            if (not bot.entry_journal.owns(trade) or trade.has_open_orders
                    or bot.config.get('dry_run') is not True or not bot.native_paper_exchange()):
                continue
            span=first_missing_span(bot.policy.bars,symbol,start,end,wall_ms())
            if span is None:
                continue
            start,end=span
            try:
                bot.policy.candles.query(bot,symbol,MINUTE,start,end,(end-start)//MINUTE,contiguous=True)
            except (Refused,ValueError):
                # Keep the recovery out of the original decision path. The
                # next real protection pass can stage the same missing range.
                continue

        context,self._pending_context=self._pending_context,{}
        for trade,symbol,width,start,end in context.values():
            if (not bot.entry_journal.owns(trade) or trade.has_open_orders
                    or bot.config.get('dry_run') is not True or not bot.native_paper_exchange()
                    or bot.policy.bars.range(symbol,width,start,end,wall_ms())):
                continue
            try:
                bot.policy.candles.query(bot,symbol,width,start,end,1,contiguous=True)
            except (Refused,ValueError):
                continue


def age_has_no_weak_sample(entry_clock, end):
    age=end-entry_clock
    return age<60*MINUTE or age%(30*MINUTE)!=0


def store_facts(bot):
    return bot.policy.facts.features
