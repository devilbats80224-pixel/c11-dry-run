"""Closed allowlist for market-history diagnostics at the retained pipe."""
from diagnostic_schema import PATTERN, Q, TTL
from exact_symbol import quote_contract_shape

PAGE_SCHEMA = 'c11-shared-history-page-v1'
SCHEDULE_SCHEMA = 'c11-primary-schedule-v1'

ARCHIVE_EVIDENCE_REASONS = frozenset(('AUTO_ARCHIVE_DAILY_FALLBACK_PLANNED',
                                      'AUTO_ARCHIVE_DAILY_FALLBACK_INSTALLED'))
SCHEDULE_REASONS = ARCHIVE_EVIDENCE_REASONS | frozenset((
    'NO_CURRENT_FACTS', 'OWNER_CYCLE_UNAVAILABLE', 'PROTECTION_PRIORITY',
    'WRONG_BOUNDARY', 'NW_LOOKBACK_UNAVAILABLE', 'OTHER_HISTORY_PENDING',
    'NO_PROVISIONAL_SCOPE', 'SCOPE_NOT_CURRENT', 'NO_PID_HEADROOM',
    'PREPARATION_REFUSED', 'SQLITE_BUSY',
    'REVIEWED_HISTORY_EXCLUDED',
    'AUTO_ARCHIVE_QUEUED', 'AUTO_ARCHIVE_FETCHING', 'AUTO_ARCHIVE_SEGMENT_VERIFIED',
    'AUTO_ARCHIVE_VERIFIED_WAITING_OWNER', 'AUTO_RETAINED_MINUTES_QUEUED',
    'AUTO_ARCHIVE_NO_VERIFIED_ORIGIN', 'AUTO_ARCHIVE_QUEUE_BUDGET', 'AUTO_ARCHIVE_NO_CLOSED_DAY',
    'AUTO_ARCHIVE_FILE_MISSING', 'AUTO_ARCHIVE_BUDGET', 'AUTO_ARCHIVE_TRANSIENT',
    'AUTO_ARCHIVE_NOT_AVAILABLE', 'AUTO_ARCHIVE_UNVERIFIED', 'AUTO_ARCHIVE_CANCELLED',
    'AUTO_ARCHIVE_ORIGIN_GAP', 'AUTO_ARCHIVE_CONTINUITY_GAP',
    'COLD_PREFIX_NO_REVIEWED_SOURCE', 'COLD_PREFIX_RANGE_HELD', 'COLD_PREFIX_QUEUED', 'COLD_PREFIX_REFUSED', 'COLD_PREFIX_REVIEW_EXPIRED',
))
BUDGET_REASONS = (
    'HISTORY_BUDGET_WINDOW_NOT_READY', 'HISTORY_BUDGET_PAUSED', 'HISTORY_BUDGET_REQUEST_COUNT',
    'HISTORY_BUDGET_WEIGHT_COUNT', 'HISTORY_BUDGET_IP_RESERVE',
)
STAGES = {
    'PAGE_PLANNED': (),
    'SCHEDULE_REJECTED': ('PENDING_BOOK', 'PENDING_AUTHORITY'),
    'RESERVE_REJECTED': ('HISTORY_MARKER_OR_CURRENT_REFUSED', 'HISTORY_SHARED_METER_STALE',
                         'HISTORY_SHARED_METER_UNKNOWN', 'HISTORY_SHARED_LIMIT', 'HISTORY_PAGE_HELD') + BUDGET_REASONS,
    'RESERVED': (),
    'READY_READ': (),
    'GRANT_REJECTED': ('SCOPE_OR_SHARED_BUDGET', 'HISTORY_MARKER_OR_CURRENT_REFUSED',
                       'HISTORY_SHARED_METER_STALE', 'HISTORY_SHARED_METER_UNKNOWN') + BUDGET_REASONS,
    'GRANT_QUEUED': (),
    'GRANT_WRITTEN': (),
    'PHYSICAL_200_HEADERS': (),
    'REPLY_ACCEPTED': (),
    'REPLY_REJECTED': ('STALE_SCOPE_OR_DELIVERY', 'SCOPE_INVALID_AT_READ', 'PARENT_DELIVERY_EXPIRED',
                       'SCOPE_AND_PARENT_DELIVERY_EXPIRED', 'PROTOCOL', 'HTTP_STATUS', 'NO_HTTP_RECEIPT',
                       'NOT_DISPATCHED_BY_CHILD', 'WEIGHT_HEADER', 'RECEIPT_TIME', 'ROW_COUNT', 'UNPROVED_TERMINAL_FRAGMENT',
                       'BOOTSTRAP_WIRE_TIME', 'SWEEP_INVALID_SUBSET'),
    'EXPIRED': ('STALE_SCOPE', 'NO_REPLY', 'NO_READY'),
    'PEER_ENDED': ('WITHOUT_REPLY', 'BEFORE_GRANT'),
    'PERSISTED': (),
    'PERSIST_REJECTED': ('DELIVERY_SCOPE_LOST', 'INVALID_RECEIPT_CLOCK', 'NATIVE_BATCH_REFUSED', 'SQLITE_BUSY', 'TERMINAL_RECEIPT_UNPROVED',
                         'HISTORICAL_RECEIPT_UNPROVED', 'SWEEP_INVALID_RECEIPT_CLOCK', 'SWEEP_NATIVE_BATCH_REFUSED'),
    'SWEEP_PAGE_PLANNED': (),
    'SWEEP_MINUTES_PERSISTED': (),
}
PAGE_KEYS = frozenset(('schema', 'symbol', 'generation', 'end_ms', 'page_start_ms',
                       'page_end_ms', 'requested_rows', 'stage', 'at_ms'))
PRE_GO_SCOPE_REASONS = frozenset((
    'EXACT_TERMINAL_JOB_INVALID', 'TERMINAL_FACT_IDENTITY_MISMATCH',
    'OWNER_CYCLE_UNAVAILABLE', 'PROTECTION_PRIORITY', 'PROVISIONAL_SCOPE_OUTSIDE_LEASE',
    'CURRENT_FACT_UNAVAILABLE', 'ORIGINAL_SCOPE_NOT_CURRENT',
    'ORIGINAL_WIRE_PENDING', 'ORIGINAL_SCOPE_ALREADY_FROZEN',
))
METADATA = {
    "parent_delivery_margin_ms": (-600000, 600000),
    'grant_ms': (0, 2**63-1), 'wire_ms': (0, 2**63-1), 'response_ms': (0, 2**63-1),
    'http_status': (0, 599), 'reply_rows': (0, 4096),
}


def is_int(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def valid_identity(event):
    symbol, generation = event.get('symbol'), event.get('generation')
    return (type(symbol) is str and len(symbol) <= 54 and (PATTERN.fullmatch(symbol) is not None or quote_contract_shape(symbol))
            and is_int(generation, 1, 2**63-1))


def accepted_history_trace(event):
    end, now = event.get('end_ms'), event.get('at_ms')
    if not is_int(end, Q, 2**63-1) or end % Q or not is_int(now, end, end+Q):
        return False
    if event['schema'] == SCHEDULE_SCHEMA:
        keys = {'schema', 'end_ms', 'at_ms', 'reason'}
        reason = event.get('reason')
        return (type(reason) is str and reason in SCHEDULE_REASONS
                and now < end+(900_000 if reason in ARCHIVE_EVIDENCE_REASONS else TTL)
                and (set(event) == keys or
                     (set(event) == keys | {'symbol', 'generation'} and valid_identity(event))))
    if event['schema'] != PAGE_SCHEMA or not PAGE_KEYS <= event.keys() or not valid_identity(event):
        return False
    if set(event) - PAGE_KEYS - METADATA.keys() - {'stage_reason','pre_go_scope_reason'}:
        return False
    stage, reason = event['stage'], event.get('stage_reason')
    if type(stage) is not str or stage not in STAGES:
        return False
    reasons = STAGES[stage]
    if reasons:
        if type(reason) is not str or reason not in reasons:
            return False
    elif 'stage_reason' in event:
        return False
    if 'pre_go_scope_reason' in event:
        denial=event['pre_go_scope_reason']
        if (stage!='REPLY_REJECTED' or reason not in ('SCOPE_INVALID_AT_READ','SCOPE_AND_PARENT_DELIVERY_EXPIRED')
                or type(denial) is not str or denial not in PRE_GO_SCOPE_REASONS
                or any(event.get(k) is not None for k in ('grant_ms','wire_ms','response_ms','http_status','reply_rows'))
                or event['page_end_ms']!=end or event['requested_rows']!=15):
            return False
    a, b, n = (event[k] for k in ('page_start_ms', 'page_end_ms', 'requested_rows'))
    if not (is_int(a, Q, end) and is_int(b, a+Q, end) and a % Q == b % Q == 0
            and is_int(n, 15, 495) and b-a == n*60_000):
        return False
    return all(k not in event or event[k] is None or is_int(event[k], lo, hi)
               for k, (lo, hi) in METADATA.items())
