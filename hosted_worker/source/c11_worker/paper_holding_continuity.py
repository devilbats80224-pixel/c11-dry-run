"""Original-rule, no-action continuity for an expired simulated holding minute."""
from causal_bars import HOUR, MINUTE, QUARTER
from causal_exit_basis import Holding, NativeHoldingEvidence, advance_close, contour_context
from bridge_protocol import Refused
from entry_verdict_receipt import unavailable_order_fact
from native_protection import wall_ms
from policy_snapshot import Bar


# Match the native holding reader's bounded prefix on each pass.
GAP_SCAN_MINUTES = 30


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

    def _step(self, bot, trade, symbol, state, row, tick, buffer, supplemental, now):
        end=row.open_ms+MINUTE
        deadline=min(now,end+MINUTE-1)
        if row.received_ms<=deadline:
            return super()._step(bot,trade,symbol,state,row,tick,buffer,supplemental,now)
        deny=lambda:unavailable_order_fact('ENTRY_FACTS_INCUMBENT_ORIGINAL_MINUTE_LATE')
        if not (end+MINUTE<=row.received_ms<=now and now>=end+MINUTE and not supplemental
                and continuity_allowed(bot,trade,state,end)
                and age_has_no_weak_sample(state.old.entry_E,end)
                and row.low>max(buffer,state.floor(),state.mature.line)):
            return deny()

        store=bot.policy.bars
        # Exact originally available features only. The public candle has
        # its real late receipt and never supplies a historical order clock.
        original=getattr(store_facts(bot),'read_original_clock',None)
        feature=original(bot,trade.pair,end,deadline) if callable(original) else None
        if feature is None or feature['observed_at_ms']>deadline:
            return deny()
        finish=end//HOUR*HOUR
        hours=store.range(symbol,HOUR,finish-2*HOUR,finish,deadline)
        if len(hours)==2:
            hour=dict(end_E=finish,available_E=finish,last=hours[-1].quote,previous=hours[-2].quote)
        else:
            hour=dict(end_E=None,available_E=None,last=None,previous=None)
        result=advance_close(state,Bar(end,row.op,row.high,row.low,row.close),hour=hour,feature=feature,
            tick=tick,buffer=buffer,supplemental=False,weak=lambda:'NOT_SCHEDULED',
            early2=lambda *_:None,mature_grid=((),()),
            past_contour=contour_context(store,symbol,end-MINUTE,deadline))
        if (result is None or result.blocked or not result.old.held
                or result.old.pending or result.atr.pending or result.queue()
                or result.old.hard_stop!=state.old.hard_stop or result.floor()<state.floor()):
            return deny()
        return result

    def read(self, bot, trade, active):
        current=super().read(bot,trade,active)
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
        if not self._pending_gap:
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


def age_has_no_weak_sample(entry_clock, end):
    age=end-entry_clock
    return age<60*MINUTE or age%(30*MINUTE)!=0


def store_facts(bot):
    return bot.policy.facts.features
