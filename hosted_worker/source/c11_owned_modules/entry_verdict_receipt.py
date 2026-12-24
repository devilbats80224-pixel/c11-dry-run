"""Passive, exact-owner entry diagnostics. No evaluation or I/O into trade state."""
from collections import OrderedDict
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
import time

ACTIVE = ContextVar("c11_entry_verdict", default=None)
PRIMARY_READ_ATTEMPT = ContextVar("c11_primary_read_attempt", default=None)
ADMISSION = ContextVar("c11_native_admission", default=None)
ORDER_FACT = ContextVar("c11_order_fact_first_denial", default=None)
NATIVE_ORDER_DETAIL = ContextVar("c11_native_order_first_denial", default=None)
DIAGNOSTIC_SINK = ContextVar("c11_entry_verdict_diagnostic_sink", default=None)
SCHEMA = "c11-entry-verdict-v1"
Q = 900_000
ROUTES = frozenset(("c11_primary", "c11_nw5", "c11_supplement"))
PRIMARY_REASONS = frozenset((
    "NO_PRIMARY_SIGNAL", "NATIVE_PRIMARY_CALC_UNAVAILABLE", "NATIVE_INPUT_UNAVAILABLE",
    "NATIVE_FRAME_END_MISMATCH", "NATIVE_UNRECORDED_PRIMARY", "PRIMARY_SIGNAL_ONLY",
    "BAD_OR_EXPIRED_DECISION_CLOCK", "CANDLE_SYMBOL_MISMATCH", "OI20_BINDING_UNKNOWN",
    "OI20_BELOW_THRESHOLD", "RPD5_SAME_E_UNKNOWN", "RPD5_NOT_LONG_NONNEGATIVE",
    "RPD5_PRODUCER_INPUT_INVALID", "MINUTE_INPUT_INVALID", "MINUTE_SERIES_INCOMPLETE",
    "NW15_NO_PRIMARY", "CLOSED5_REJECTED_BREAK", "CLOSED5_UNKNOWN", "MALFORMED_INPUT",
    "NATIVE_RANK_AUTHORITY_UNAVAILABLE", "NATIVE_RANK_LEASE_EXPIRED",
    "NATIVE_READY_HANDOFF_UNAVAILABLE", "NATIVE_JOURNAL_NOT_READY",
    "NATIVE_HANDOFF_NOT_ACTIVE", "NATIVE_HANDOFF_IDENTITY_MISMATCH", "NATIVE_HANDOFF_GENERATION_CHANGED",
    "NATIVE_HANDOFF_EXPIRED", "NATIVE_HANDOFF_AUTHORITY_REFUSED", "NATIVE_HANDOFF_READY_CLOCK_UNVERIFIED",
    "NATIVE_HANDOFF_FRAME_CHANGED", "NATIVE_HANDOFF_DATA_INCOMPLETE",
    "NATIVE_READ_SCOPE_EXPIRED", "NATIVE_RPD_COMMIT_NOT_PROVEN",
    "BAD_DECISION_CLOCK", "BAD_SOURCE_CLOCK", "MISSING_CURRENT_CLOSED_15M", "GAP_OR_WARMUP",
    "NO_SAME_E_1M_CLOSE", "1M_15M_CLOSE_MISMATCH", "NW_OSCILLATOR_UNKNOWN",
    "NATIVE_EVIDENCE_ERROR",  # Retain the old reason for installed versions.
    "NATIVE_EVIDENCE_SCOPE_ERROR", "NATIVE_EVIDENCE_HANDOFF_ERROR", "NATIVE_EVIDENCE_FEATURE_INPUT_ERROR",
))
ADMISSION_REASONS = frozenset((
    "NATIVE_ENTRY_PAIR_LOCKED",
    "NATIVE_ENTRY_DEPTH_REJECTED", "NATIVE_ENTRY_NOT_REQUESTED",
))
ORDER_FACT_REASONS = frozenset((
    "ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE", "ENTRY_FACTS_PAIR_MISMATCH",
    "ENTRY_CACHED_SIGNAL_NOT_CURRENT",
    "ENTRY_FACTS_JOURNAL_NOT_READY", "ENTRY_FACTS_NOT_PAPER",
    "ENTRY_FACTS_ATR_UNAVAILABLE", "ENTRY_FACTS_ATR_SCOPE_UNAVAILABLE",
    "ENTRY_FACTS_SIGNAL_CLOSE_UNAVAILABLE", "ENTRY_FACTS_ACTIVE_MINUTE_UNAVAILABLE",
    "ENTRY_FACTS_QUOTE_CLOCK_INVALID", "ENTRY_FACTS_QUOTE_STALE",
    "ENTRY_FACTS_EXECUTABLE_SIDE_MISMATCH", "ENTRY_FACTS_EXECUTABLE_QUOTE_INVALID",
    "ENTRY_FACTS_CLOSED_OPEN_PRICE_MISMATCH", "ENTRY_FACTS_ATR_AFTER_QUOTE",
    "ENTRY_FACTS_CLOCK_UNAVAILABLE", "ENTRY_FACTS_CLOCK_NOT_CURRENT",
    "ENTRY_FACTS_STRUCTURE_UNAVAILABLE", "ENTRY_FACTS_CURRENT_5M_UNAVAILABLE",
    "ENTRY_FACTS_PRIOR_HOUR_UNAVAILABLE", "ENTRY_FACTS_STRUCTURE_UNKNOWN",
    "ENTRY_FACTS_ARCHIVE_HALF_UNAVAILABLE", "ENTRY_FACTS_INCUMBENT_UNAVAILABLE",
    "ENTRY_FACTS_INCUMBENT_PRIOR_EXIT_UNSETTLED",
    "ENTRY_FACTS_INCUMBENT_HOLDING_BINDING_MISMATCH",
    "ENTRY_FACTS_INCUMBENT_CURRENT_MARK_UNAVAILABLE",
    "ENTRY_FACTS_INCUMBENT_ORIGINAL_FEATURE_UNAVAILABLE",
    "ENTRY_FACTS_INCUMBENT_ORIGINAL_MINUTE_LATE",
    "ENTRY_FACTS_EVIDENCE_ERROR",
    "ENTRY_PAPER_DEPTH_DEADLINE", "ENTRY_PAPER_DEPTH_CLOCK_INVALID",
    "ENTRY_PAPER_DEPTH_INVALID_RESPONSE", "ENTRY_PAPER_DEPTH_WRONG_PAIR",
    "ENTRY_PAPER_DEPTH_STALE", "ENTRY_PAPER_DEPTH_INVALID_ASKS",
    "ENTRY_PAPER_DEPTH_AVAILABLE_SIZE_SHORT",
))
ORDER_REASONS = ORDER_FACT_REASONS | frozenset((
    "ENTRY_PAPER_ROUTE_GUARD", "ENTRY_FACTS_UNAVAILABLE", "ENTRY_PRICE_MISMATCH",
    "ENTRY_PAPER_ASK_NOT_EXECUTABLE", "ENTRY_PAPER_MARKET_DEPTH_UNVERIFIED",
    "ENTRY_SCOPE_MISMATCH", "ENTRY_POSITION_STATE_CHANGED", "ENTRY_PRIMARY_RECHECK_DENIED",
    "ENTRY_NW5_ROUTE_NOT_BOUND", "ENTRY_SUPPLEMENT_NOT_AVAILABLE", "ENTRY_PLAN_ERROR",
    "ENTRY_PLAN_REFERENCE_ERROR", "ENTRY_PLAN_DEPTH_ERROR", "ENTRY_PLAN_EXECUTION_ERROR",
    "ENTRY_PLAN_MAINTENANCE_TIER_UNKNOWN", "ENTRY_PLAN_MAINTENANCE_TIER_CONFLICT",
    "ENTRY_SIZING_OR_RISK_PLAN_REFUSED", "ENTRY_RESERVATION_REFUSED",
    "NATIVE_ORDER_SENT", "NATIVE_ORDER_NOT_ACCEPTED", "NATIVE_PAPER_EXECUTION_NO_MARKET_RESPONSE",
))

REASONS_BY_PHASE = {
    "primary": PRIMARY_REASONS,
    "admission": ADMISSION_REASONS,
    "order": ORDER_REASONS,
}
VERDICT_FIELDS = frozenset(("schema", "symbol", "end_ms", "phase", "reason", "route", "observed_ms"))


def valid_base(base):
    return 0 < len(base) <= 19 and base.isalnum()


def route_valid(route, end, phase, reason):
    return (type(route) is str and route in ROUTES
            and type(end) is int and 0 < end < 2**63
            and end % (Q if route == "c11_primary" else 300_000) == 0
            and type(phase) is str and type(reason) is str
            and reason in REASONS_BY_PHASE.get(phase, ()))


def accepted_verdict_event(row):
    if type(row) is not dict or set(row) != VERDICT_FIELDS or row["schema"] != SCHEMA:
        return False
    symbol = row["symbol"]
    observed = row["observed_ms"]
    return (type(symbol) is str and symbol.endswith("USDT") and valid_base(symbol[:-4])
            and type(observed) is int and 0 < observed < 2**63
            and route_valid(row["route"], row["end_ms"], row["phase"], row["reason"]))

def identity(pair, end, width):
    if type(pair) is not str or not pair.endswith("/USDT:USDT") or type(end) is not int or not 0 < end or end % width:
        return None
    base = pair.removesuffix("/USDT:USDT")
    return (base+"USDT", end) if valid_base(base) else None

def mark_primary(reason, force=False):
    state = ACTIVE.get()
    if state is None or type(reason) is not str or reason not in PRIMARY_REASONS:
        return
    if force or state[0] is None:
        state[0] = reason

ORDER_DETAIL_BY_REASON = {
    "NATIVE_ORDER_NOT_ACCEPTED": frozenset((
        "NATIVE_CUSTOM_STAKE_PLAN_MISSING", "NATIVE_CUSTOM_STAKE_PAIR",
        "NATIVE_CUSTOM_STAKE_SIDE", "NATIVE_CUSTOM_STAKE_LEVERAGE",
        "NATIVE_CUSTOM_STAKE_ROUTE", "NATIVE_CUSTOM_STAKE_RATE",
        "NATIVE_CUSTOM_STAKE_MAXIMUM_INVALID", "NATIVE_CUSTOM_STAKE_MINIMUM",
        "NATIVE_CUSTOM_STAKE_MAXIMUM",
        "NATIVE_STAKE_ENGINE_ZERO", "NATIVE_STAKE_PLAN_MISSING",
        "NATIVE_STAKE_RATE_MISMATCH", "NATIVE_STAKE_AMOUNT_MISMATCH",
        "NATIVE_STAKE_LEVERAGE_MISMATCH", "NATIVE_STAKE_CONTRACT_PRECISION_MISMATCH",
        "NATIVE_DISPATCH_CANDIDATE_MISSING", "NATIVE_DISPATCH_RANK_UNVERIFIED",
        "NATIVE_DISPATCH_GENERATION_MISMATCH", "NATIVE_DISPATCH_CLOCK_MISSING",
        "NATIVE_DISPATCH_PLAN_MISSING", "NATIVE_DISPATCH_CLOCK_PLAN_MISMATCH",
        "NATIVE_DISPATCH_OBSERVATION_MISSING", "NATIVE_DISPATCH_OBSERVATION_PAIR",
        "NATIVE_DISPATCH_OBSERVATION_RATE", "NATIVE_DISPATCH_OBSERVATION_EXPIRED",
        "NATIVE_CONFIRM_PLAN_MISSING", "NATIVE_CONFIRM_SIDE", "NATIVE_CONFIRM_PAIR",
        "NATIVE_CONFIRM_RATE", "NATIVE_CONFIRM_ROUTE",
        "NATIVE_PARENT_FALSE_BEFORE_ORDER", "NATIVE_PARENT_FALSE_ORDER_STARTED",
        "NATIVE_PARENT_FALSE_AFTER_RESPONSE", "NATIVE_RESPONSE_ZERO_FILL",
    )),
    "ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE": frozenset((
        "PRIMARY_DIRECT_INPUT_UNAVAILABLE", "PRIMARY_RECEIPT_BINDING_MISMATCH",
        "PRIMARY_RECEIPT_NOT_CURRENT", "PRIMARY_CANDIDATE_MISSING",
        "PRIMARY_RANK_UNVERIFIED", "PRIMARY_CANDIDATE_BINDING_MISMATCH",
        "PRIMARY_RATIO_INVALID_OR_BELOW_THRESHOLD", "PRIMARY_CANDIDATE_LEASE_EXPIRED",
    )),
    "ENTRY_FACTS_INCUMBENT_UNAVAILABLE": frozenset((
        "INCUMBENT_NOT_NATIVE_PAPER", "INCUMBENT_CAMPAIGN_ENTRY_UNBOUND",
        "INCUMBENT_EARLY_REPLAY_WINDOW", "INCUMBENT_EARLY_BUFFER_BOUNDARY",
        "INCUMBENT_EARLY_MINUTE_HISTORY_UNAVAILABLE", "INCUMBENT_EARLY_FILL_BASIS_MISMATCH",
        "INCUMBENT_EARLY_REPLAY_REJECTED", "INCUMBENT_EARLY_REPLAY_UNAVAILABLE",
        "INCUMBENT_NATIVE_PRIORITY_NOT_READY", "INCUMBENT_SIZING_READER_UNAVAILABLE",
        "INCUMBENT_PRIOR_SIZING_EVIDENCE_UNAVAILABLE", "INCUMBENT_CURRENT_EXIT_BASIS_UNAVAILABLE",
        "INCUMBENT_CURRENT_EXIT_BASIS_MISMATCH", "INCUMBENT_HOLDING_BLOCKED", "INCUMBENT_HOLDING_QUEUE_PENDING",
        "INCUMBENT_HOLDING_STATE_PENDING", "INCUMBENT_HOLDING_ATR_PENDING", "INCUMBENT_HOLDING_NOT_HELD",
        "INCUMBENT_HOLDING_CLOSE_MISMATCH", "INCUMBENT_HOLDING_ENTRY_MISMATCH", "INCUMBENT_HOLDING_STOP_MISMATCH",
        "INCUMBENT_POSITION_FACTS_INVALID", "INCUMBENT_POSITION_TYPE_UNAVAILABLE", "INCUMBENT_POSITION_NATIVE_BINDING_MISMATCH",
    )),
    "ENTRY_FACTS_INCUMBENT_HOLDING_BINDING_MISMATCH": frozenset((
        "HOLDING_COMPONENT_BASELINE_UNAVAILABLE", "HOLDING_IDENTITY_CHANGED",
        "HOLDING_ENTRY_CHANGED", "HOLDING_PROTECTION_CHANGED", "HOLDING_EPISODE_CHANGED",
        "HOLDING_REPLAY_START_CHANGED", "HOLDING_MULTIPLE_GROUPS_CHANGED",
        "HOLDING_UNCLASSIFIED",
    )),
}


class HoldingBindingDiagnostics:
    """Bounded in-process evidence only; no database schema or historical receipt changes."""
    _categories = ("HOLDING_IDENTITY_CHANGED", "HOLDING_ENTRY_CHANGED",
                   "HOLDING_PROTECTION_CHANGED", "HOLDING_EPISODE_CHANGED",
                   "HOLDING_REPLAY_START_CHANGED")

    def __init__(self):
        self._verified = OrderedDict()

    def detail(self, stored, current, parts, replay_start):
        """Call only with the aggregate from a persisted read and its unchanged recomputation."""
        try:
            prior = self._verified.get(stored)
            if stored == current and prior is not None:
                return None
            if stored != current and prior is None:
                return "HOLDING_COMPONENT_BASELINE_UNAVAILABLE"
            groups = (parts[:3], parts[3:6], parts[6:9], parts[9:], replay_start)
            serialized = tuple(json.dumps(g, allow_nan=False).encode() for g in groups)
            if any(len(x) > 16384 for x in serialized):
                return "HOLDING_COMPONENT_BASELINE_UNAVAILABLE"
            observed = tuple(sha256(b"c11-holding-diagnostic-v1:" + str(i).encode() + b":" + x).digest()
                             for i, x in enumerate(serialized))
            if stored == current:
                self._verified[stored] = observed
                self._verified.move_to_end(stored)
                if len(self._verified) > 32:
                    self._verified.popitem(last=False)
                return None
            changes = [cat for cat, a, b in zip(self._categories, prior, observed) if a != b]
            return (changes[0] if len(changes) == 1 else
                    "HOLDING_MULTIPLE_GROUPS_CHANGED" if changes else "HOLDING_UNCLASSIFIED")
        except Exception:
            # Diagnostic bookkeeping must never authorize or refuse a trade.
            return "HOLDING_COMPONENT_BASELINE_UNAVAILABLE"


def unavailable_order_fact(reason, detail=None):
    """Record one allowlisted first denial only for a bound native attempt."""
    state = ORDER_FACT.get()
    if state is not None and state[0] is None and type(reason) is str and reason in ORDER_FACT_REASONS:
        state[0] = reason
        if len(state) > 1 and type(detail) is str and detail in ORDER_DETAIL_BY_REASON.get(reason, ()):
            state[1] = detail
    return None


def mark_native_order_detail(detail):
    """Passive first false boundary during one exact, scoped primary native call."""
    state = NATIVE_ORDER_DETAIL.get()
    if (type(state) is list and len(state) == 1 and state[0] is None
            and type(detail) is str and detail in ORDER_DETAIL_BY_REASON["NATIVE_ORDER_NOT_ACCEPTED"]):
        state[0] = detail


def observe_native_order_response(order):
    """Match only the native expired/rejected zero-fill return shape."""
    if NATIVE_ORDER_DETAIL.get() is None:
        return
    try:
        if type(order) is not dict or order.get("status") not in ("expired", "rejected"):
            return
        filled = order.get("filled")
        zero = (filled == 0) if type(filled) in (int, float) else False
        if (type(filled) is str and len(filled) <= 64
                and re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", filled)):
            # Never underflow a nonzero native string to binary float zero.
            exact = Decimal(filled)
            zero = exact.is_finite() and exact.is_zero()
        if zero:
            mark_native_order_detail("NATIVE_RESPONSE_ZERO_FILL")
    except (ValueError, TypeError, OverflowError, KeyError, InvalidOperation):
        # This diagnostic cannot change the original native response path.
        pass


DETAIL_SCHEMA = "c11-entry-order-detail-v1"


def accepted_order_detail_event(row):
    if type(row) is not dict or set(row) != {"schema", "symbol", "end_ms", "observed_ms", "reason", "detail"} or row["schema"] != DETAIL_SCHEMA:
        return False
    s, end, observed, reason, detail = (row[k] for k in ("symbol", "end_ms", "observed_ms", "reason", "detail"))
    return (type(s) is str and s.endswith("USDT") and valid_base(s[:-4])
            and type(end) is int and 0 < end < 2**63 and end % Q == 0
            and type(observed) is int and 0 < observed < 2**63
            and type(reason) is str and type(detail) is str
            and detail in ORDER_DETAIL_BY_REASON.get(reason, ()))


def publish_order_detail(pair, end, reason, detail, route):
    if route != "c11_primary" or type(reason) is not str or type(detail) is not str or detail not in ORDER_DETAIL_BY_REASON.get(reason, ()):
        return
    key = identity(pair, end, Q)
    if key is None:
        return
    try:
        sink = DIAGNOSTIC_SINK.get()
        if sink is not None:
            row = dict(schema=DETAIL_SCHEMA, symbol=key[0], end_ms=key[1],
                       observed_ms=time.time_ns() // 1_000_000, reason=reason, detail=detail)
            sink((json.dumps(row, separators=(",", ":")) + "\n").encode("utf-8"))
    except Exception:
        # A supplemental observation cannot affect the legacy denial.
        pass


def publish(pair, end, phase, reason, route="c11_primary"):
    if not route_valid(route, end, phase, reason):
        return
    key = identity(pair, end, Q if route == "c11_primary" else 300_000)
    if key is None:
        return
    row = dict(schema=SCHEMA, symbol=key[0], end_ms=key[1], phase=phase,
               reason=reason, route=route, observed_ms=time.time_ns() // 1_000_000)
    # A bound production sink alone is permitted to emit here. Never fall
    # back to raw stdout if that sink refuses or is temporarily unavailable.
    try:
        line = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        sink = DIAGNOSTIC_SINK.get()
        if sink is None:
            print(line, flush=True)
        else:
            sink((line + "\n").encode("utf-8"))
    except (OSError, RuntimeError, ValueError):
        pass
