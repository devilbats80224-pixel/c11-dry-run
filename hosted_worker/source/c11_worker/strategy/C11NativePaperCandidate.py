"""Freqtrade strategy callbacks for the bounded, verified C11 primary path."""
from dataclasses import dataclass
from math import isfinite
from types import MappingProxyType

from analyzed_frame import exact_analyzed_ohlcv
from committed_projection import frame_sha

from C11OfflineAssemblyV2 import C11OfflineAssemblyV2
from entry_verdict_receipt import ADMISSION, mark_primary, mark_native_order_detail
from c11_arithmetic import partial_geometry, partial_open_plan
from freqtrade.exchange import timeframe_to_msecs
from freqtrade.exceptions import OperationalException


@dataclass(frozen=True)
class PrimaryExecutionReceipt:
    pair: str
    end: int
    frame_digest: str
    inputs: MappingProxyType
    clock: object


def primary_frame_digest(frame, end):
    try:
        return frame_sha(exact_analyzed_ohlcv(frame), end)[0]
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError):
        return None


class C11NativePaperCandidate(C11OfflineAssemblyV2):
    position_adjustment_enable = True
    order_types = {'entry': 'market', 'exit': 'market', 'stoploss': 'market', 'stoploss_on_exchange': False}
    order_time_in_force = {'entry': 'gtc', 'exit': 'gtc'}

    def bot_start(self, **kwargs):
        raise OperationalException('C11_MANAGED_RUNTIME_AND_SOURCE_NOT_RELEASED')

    def populate_entry_trend(self, dataframe, metadata):
        out = super().populate_entry_trend(dataframe, metadata)
        receipts = self.__dict__.setdefault('_c11_primary_execution_receipts', {})
        pair = metadata['pair']
        receipts.pop(pair, None)
        inputs = getattr(self, 'primary_inputs', None)
        if inputs is None or out.empty:
            mark_primary('NATIVE_INPUT_UNAVAILABLE')
            return out
        evidence = inputs(pair)
        if not evidence:
            mark_primary('NATIVE_INPUT_UNAVAILABLE')
            return out
        scope = evidence['scope']
        if scope.end_ms != int(out.iloc[-1]['date'].timestamp()*1000) + timeframe_to_msecs(self.timeframe):
            mark_primary('NATIVE_FRAME_END_MISMATCH', force=True)
            return out
        decision = self.preview_primary(**evidence)
        reason = ('PRIMARY_SIGNAL_ONLY' if decision.state == 'PRIMARY_SIGNAL_ONLY'
                  else 'NO_PRIMARY_SIGNAL' if decision.state == 'NO_SIGNAL' else decision.reason)
        mark_primary(reason, force=True)
        if decision.state == 'PRIMARY_SIGNAL_ONLY':
            digest = primary_frame_digest(out, scope.end_ms)
            if digest is not None:
                for key, previous in tuple(receipts.items()):
                    if previous.end != scope.end_ms:
                        del receipts[key]
                capture = getattr(self, 'capture_primary_clock', None)
                clock = capture(pair, evidence) if callable(capture) else None
                receipts[pair] = PrimaryExecutionReceipt(
                    pair, scope.end_ms, digest, MappingProxyType(dict(evidence)), clock)
            out.iat[-1, out.columns.get_loc('enter_long')] = 1
            out.iat[-1, out.columns.get_loc('enter_tag')] = 'c11_primary'
        return out

    def get_entry_signal(self, pair, timeframe, dataframe):
        result = super().get_entry_signal(pair, timeframe, dataframe)
        trace = ADMISSION.get()
        if trace is not None and trace['pair'] == pair:
            trace['primary_receipt'] = None
            if result[0] and result[1] == 'c11_primary':
                try:
                    closed = dataframe.iloc[-1]['date']
                    end = int(closed.timestamp()*1000) + timeframe_to_msecs(timeframe)
                    trace['end'] = end
                    saved = self.__dict__.get('_c11_primary_execution_receipts', {}).get(pair)
                    if (type(saved) is PrimaryExecutionReceipt and saved.end == end
                            and primary_frame_digest(dataframe, end) == saved.frame_digest):
                        trace['primary_receipt'] = saved
                except (ValueError, AttributeError, KeyError, TypeError, IndexError, OverflowError):
                    pass
        return result

    def is_pair_locked(self, pair, *args, **kwargs):
        result = super().is_pair_locked(pair, *args, **kwargs)
        trace = ADMISSION.get()
        if trace is not None and trace['pair'] == pair and result:
            trace['reason'] = 'NATIVE_ENTRY_PAIR_LOCKED'
        return result

    def leverage(self, **kwargs):
        return 5.

    def custom_stake_amount(self, pair, current_rate, max_stake, min_stake, leverage, entry_tag, side, **kwargs):
        plan = getattr(self, 'entry_plan', None)
        if plan is None:
            detail = 'NATIVE_CUSTOM_STAKE_PLAN_MISSING'
        elif pair != plan.pair:
            detail = 'NATIVE_CUSTOM_STAKE_PAIR'
        elif side != 'long':
            detail = 'NATIVE_CUSTOM_STAKE_SIDE'
        elif leverage != 5:
            detail = 'NATIVE_CUSTOM_STAKE_LEVERAGE'
        elif entry_tag not in ('c11_primary','c11_nw5','c11_supplement'):
            detail = 'NATIVE_CUSTOM_STAKE_ROUTE'
        elif current_rate != plan.price:
            detail = 'NATIVE_CUSTOM_STAKE_RATE'
        elif not isfinite(max_stake):
            detail = 'NATIVE_CUSTOM_STAKE_MAXIMUM_INVALID'
        elif not (min_stake or 0) <= plan.stake:
            detail = 'NATIVE_CUSTOM_STAKE_MINIMUM'
        elif not plan.stake <= max_stake:
            detail = 'NATIVE_CUSTOM_STAKE_MAXIMUM'
        else:
            return plan.stake
        mark_native_order_detail(detail)
        return 0.

    def confirm_trade_entry(self, pair, amount, rate, entry_tag, side, **kwargs):
        plan = getattr(self, 'entry_plan', None)
        if plan is None:
            detail = 'NATIVE_CONFIRM_PLAN_MISSING'
        elif side != 'long':
            detail = 'NATIVE_CONFIRM_SIDE'
        elif pair != plan.pair:
            detail = 'NATIVE_CONFIRM_PAIR'
        elif rate != plan.price:
            detail = 'NATIVE_CONFIRM_RATE'
        elif entry_tag not in ('c11_primary','c11_nw5','c11_supplement'):
            detail = 'NATIVE_CONFIRM_ROUTE'
        else:
            return True
        mark_native_order_detail(detail)
        return False

    def adjust_trade_position(self, trade, current_exit_rate, **kwargs):
        facts = self.partial_facts(trade)
        if (facts is None or facts.stress is not False or trade.has_open_orders or trade.is_short
                or trade.leverage != 5 or trade.stop_loss != trade.initial_stop_loss
                or not facts.entered <= int(trade.open_date_utc.timestamp()*1000) < facts.entered+60000
                or not self.hard_guard.trim_can_resume(facts.campaign)):
            return None
        if any(order.ft_order_tag == 'EARLY_TWO5_FAIL_RECOVERY_PARTIAL' for order in trade.orders):
            return None
        if partial_geometry(entry=trade.open_rate, entered=facts.entered, decided=facts.decided,
                            completed_rows=facts.rows) is None:
            return None
        plan = partial_open_plan(quantity=trade.amount, observed_open=facts.observed_open,
                                 hard_floor=trade.stop_loss, liquidation_buffer=facts.buffer,
                                 lot=facts.lot, tick=facts.tick, min_qty=facts.min_qty,
                                 min_notional=facts.min_notional, stress=facts.stress,
                                 decision_end_ms=facts.decided, open_bar_end_ms=facts.open_end,
                                 senior_clear=facts.senior_clear)
        if plan is None:
            return None
        stake = plan['qty'] * trade.stake_amount / trade.amount
        # Freqtrade floors the negative stake conversion. Refuse rounding drift.
        if self.partial_units(trade, stake) != plan['qty']:
            return None
        if not self.entry_journal.reserve('trim', facts.campaign, facts.decided, plan['qty']):
            return None
        self.pending_trim = (trade.id, facts.campaign, facts.decided, plan['qty'])
        return -stake, 'EARLY_TWO5_FAIL_RECOVERY_PARTIAL'
