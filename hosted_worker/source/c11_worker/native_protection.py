"""Credential-free next-open and protection evidence for archived C11."""
from atr_er_state import REQUIRED_QUARTERS
from dataclasses import dataclass, replace
from decimal import Decimal
import math
import time

from atr_component import initial, close_update, ceil_tick
from atr_er_checkpoint import AtrErCheckpoint, PAGE
from bridge_protocol import need
from causal_bars import FIVE, HOUR, MINUTE, QUARTER
from confirmed_features_v1 import sample
from entry_verdict_receipt import unavailable_order_fact
from hour_stage import transport
from policy_snapshot import Bar, Published, State

# This is a maximum observation age, not a trading grace period.
BOOK_AGE_MS = 2_000


def wall_ms():
    return time.time_ns() // 1_000_000


@dataclass(frozen=True)
class NextOpen:
    symbol: str
    side: str
    open_ms: int
    price: float
    side_quantity: float
    quote_ms: int
    received_ms: int
    expires_ms: int


def active_minute_open(api, symbol, end):
    """Read exactly the active minute's real venue open, not a book quote."""
    start = wall_ms()
    if type(end) is not int or end % MINUTE or not end <= start < end + MINUTE:
        return None
    rows = api.fapiPublicGetKlines(dict(symbol=symbol, interval='1m', startTime=end,
                                       endTime=end + MINUTE - 1, limit=1))
    sampled = wall_ms()
    if (type(rows) is not list or len(rows) != 1 or sampled >= end + MINUTE
            or not start <= sampled or type(rows[0]) is not list or len(rows[0]) < 9):
        return None
    row = rows[0]
    try:
        if (int(row[0]), int(row[6])) != (end, end + MINUTE - 1) or int(row[8]) <= 0:
            return None
        op = float(row[1])
    except (ValueError, TypeError, OverflowError):
        return None
    return (op, sampled) if math.isfinite(op) and op > 0 else None


def next_open(api, symbol, end, side):
    """Prove the active candle's open and an equal, executable-side public quote."""
    start = wall_ms()
    if type(end) is not int or not end % MINUTE == 0 or not end <= start < end + MINUTE:
        return unavailable_order_fact('ENTRY_FACTS_CLOCK_NOT_CURRENT')
    need(side in ('buy', 'sell'), 'C11_OPEN_ORDER_SIDE')
    rows = api.fapiPublicGetKlines(dict(symbol=symbol, interval='1m', startTime=end,
                                       endTime=end + MINUTE - 1, limit=1))
    sampled = wall_ms()
    if (type(rows) is not list or len(rows) != 1 or sampled >= end + MINUTE
            or not start <= sampled or type(rows[0]) is not list or len(rows[0]) < 9):
        return unavailable_order_fact('ENTRY_FACTS_ACTIVE_MINUTE_UNAVAILABLE')
    row = rows[0]
    if int(row[0]) != end or int(row[6]) != end + MINUTE - 1 or int(row[8]) <= 0:
        return unavailable_order_fact('ENTRY_FACTS_ACTIVE_MINUTE_UNAVAILABLE')
    op = Decimal(row[1])
    book = api.fapiPublicGetTickerBookTicker(dict(symbol=symbol))
    received = wall_ms()
    quote = book['time']
    if book['symbol'] != symbol or type(quote) is not int or not end <= quote <= received:
        return unavailable_order_fact('ENTRY_FACTS_QUOTE_CLOCK_INVALID')
    deadline = min(end + MINUTE, quote + BOOK_AGE_MS)
    if not sampled <= received < deadline:
        return unavailable_order_fact('ENTRY_FACTS_QUOTE_STALE')
    side_price = Decimal(book['askPrice'] if side == 'buy' else book['bidPrice'])
    size = Decimal(book['askQty'] if side == 'buy' else book['bidQty'])
    if not (op.is_finite() and side_price.is_finite() and size.is_finite()
            and op == side_price and op > 0 and size > 0 and math.isfinite(float(op)) and math.isfinite(float(size))):
        reason = ('ENTRY_FACTS_EXECUTABLE_SIDE_MISMATCH'
                  if op.is_finite() and side_price.is_finite() and op != side_price
                  else 'ENTRY_FACTS_EXECUTABLE_QUOTE_INVALID')
        return unavailable_order_fact(reason)
    return NextOpen(symbol, side, end, float(op), float(size), quote, received, deadline)


@dataclass(frozen=True)
class PaperBuyDepth:
    pair: str
    asks: tuple[tuple[float,float], ...]
    received_ms: int
    expires_ms: int

    def market_cost(self, quantity):
        remaining = Decimal(str(quantity))
        if not remaining.is_finite() or remaining <= 0:
            return None
        total = Decimal(0)
        for p,q in self.asks:
            used = min(remaining, Decimal(str(q)))
            total += used * Decimal(str(p))
            remaining -= used
            if remaining == 0:
                return float(total / Decimal(str(quantity))), p
        return None


def paper_buy_depth(exchange, pair, valid_until, limit):
    start = wall_ms()
    if start >= valid_until:
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_DEADLINE')
    book = exchange.fetch_l2_order_book(pair, limit)
    now = wall_ms()
    if now >= valid_until:
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_DEADLINE')
    if not start <= now:
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_CLOCK_INVALID')
    if not isinstance(book,dict):
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_INVALID_RESPONSE')
    if book.get('symbol') != pair:
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_WRONG_PAIR')
    source_ms = book.get('timestamp')
    if source_ms is None:
        source_ms = now  # synchronous public HTTPS receipt, not a cached candle
    if type(source_ms) is not int or source_ms <= 0:
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_CLOCK_INVALID')
    source_local_floor = source_ms
    if source_ms > now or source_ms + BOOK_AGE_MS <= now:
        # Venue T and the local wall clock are not directly comparable when
        # clocks disagree. Use a fresh same-venue time response wholly after
        # the book receipt. Using the request start assigns all round-trip
        # uncertainty against freshness; transport delay cannot extend validity.
        server_time = getattr(exchange, 'fetch_paper_venue_time', None)
        if server_time is None:
            reason = 'ENTRY_PAPER_DEPTH_CLOCK_INVALID' if source_ms > now else 'ENTRY_PAPER_DEPTH_STALE'
            return unavailable_order_fact(reason)
        clock_start = now
        venue_ms = server_time()
        now = wall_ms()
        if now >= valid_until:
            return unavailable_order_fact('ENTRY_PAPER_DEPTH_DEADLINE')
        if not clock_start <= now or type(venue_ms) is not int or venue_ms < source_ms:
            return unavailable_order_fact('ENTRY_PAPER_DEPTH_CLOCK_INVALID')
        source_local_floor = clock_start - (venue_ms - source_ms)
    expires = min(valid_until, source_local_floor + BOOK_AGE_MS)
    if now >= expires:
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_STALE')
    levels = []
    try:
        rows = book['asks']
        for row in rows:
            p,q = float(row[0]),float(row[1])
            if not all(math.isfinite(x) and x > 0 for x in (p,q)) or (levels and p < levels[-1][0]):
                return unavailable_order_fact('ENTRY_PAPER_DEPTH_INVALID_ASKS')
            levels.append((p,q))
    except (KeyError, IndexError, ValueError, TypeError, OverflowError):
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_INVALID_ASKS')
    if not levels:
        return unavailable_order_fact('ENTRY_PAPER_DEPTH_INVALID_ASKS')
    return PaperBuyDepth(pair,tuple(levels),now,expires)


def paper_buy_depth_for(exchange, pair, valid_until, quantity):
    from weight_catalog import LEGAL_DEPTH
    # Begin with normal native Freqtrade depth; request larger supported
    # ranges only when the preceding snapshot actually could not cover size.
    # Each response replaces, never combines with an unrelated prior book.
    for limit in sorted(n for n in LEGAL_DEPTH if n >= 20):
        depth = paper_buy_depth(exchange,pair,valid_until,limit)
        if depth is None:
            return None
        if depth.market_cost(quantity) is not None:
            return depth
    return unavailable_order_fact('ENTRY_PAPER_DEPTH_AVAILABLE_SIZE_SHORT')


class FeatureSpan:
    """Join native closed-clock ATR/ER checkpoints without resetting their origin."""
    def __init__(self, store, candles):
        self.store, self.candles = store, candles
        self.checkpoint = AtrErCheckpoint(store)
        self.attempts = set()

    def _extend(self, bot, symbol, width, proof, target, now, allow_fetch):
        before = self.checkpoint.cursor(symbol, width, proof)
        next_open = self.checkpoint.extend(symbol, width, proof, target, now)
        key = symbol, width, target
        left = (target - next_open) // width
        # Use bounded public I/O only to fill a near tail from a known seed.
        if (not allow_fetch or key in self.attempts or not 0 < left <= PAGE
                or next_open - before >= PAGE * width):
            return
        self.attempts = {item for item in self.attempts if item[2] >= target - QUARTER}
        self.attempts.add(key)
        self.candles.query(bot, symbol, width, next_open, target, left, contiguous=True)
        self.checkpoint.extend(symbol, width, proof, target, wall_ms())

    def warm(self, bot, pair, end, *, allow_fetch=False):
        now = wall_ms()
        if type(end) is not int or end % MINUTE or end > now:
            return 'ATR_ER_INVALID_CLOCK', None
        market = bot.exchange.markets[pair]
        symbol, launch = market['id'], market['info'].get('onboardDate')
        if type(launch) is not int or launch <= 0 or launch % FIVE or launch > end:
            return 'ATR_ER_ORIGIN_UNVERIFIED', None
        warming = (end // QUARTER * QUARTER - launch) // QUARTER < REQUIRED_QUARTERS
        proof = self.store.contract_segment(symbol,launch,now)
        # A non-quarter venue timestamp is an identity, not an ATR start.
        # Admit only a separately bound, quarter-aligned computation proof.
        if launch%QUARTER and (proof is None or proof.open_ms%QUARTER):
            return 'ATR_ER_ORIGIN_UNVERIFIED', None
        if proof is None:
            return ('WARMUP_LT_401_15M' if warming else 'ATR_ER_TRUSTED_ORIGIN_REQUIRED'), None
        warming = (end // QUARTER * QUARTER - proof.open_ms) // QUARTER < REQUIRED_QUARTERS
        targets = {width: end // width * width for width in (FIVE, QUARTER)}
        for width, target in targets.items():
            self._extend(bot, symbol, width, proof, target, wall_ms(), allow_fetch)
        if warming:
            return 'WARMUP_LT_401_15M', None
        now = wall_ms()
        m5 = self.checkpoint.sample(symbol, FIVE, proof, targets[FIVE], now)
        m15 = self.checkpoint.sample(symbol, QUARTER, proof, targets[QUARTER], now)
        previous = self.checkpoint.sample(symbol, QUARTER, proof, targets[QUARTER] - QUARTER, now)
        if not (m5 and m15 and previous):
            return 'ATR_ER_CONTIGUOUS_INPUT_PENDING', None
        result, = sample([end], {targets[FIVE]: m5},
                         {targets[QUARTER]: m15, targets[QUARTER] - QUARTER: previous})
        if not result['known']:
            return 'ATR_ER_WARMUP_INCOMPLETE', None
        return 'ATR_ER_KNOWN', dict(result, origin_ms=proof.open_ms,
            observed_at_ms=max(x['actual_received_ms'] for x in (m5, m15, previous)))

    def read_original_clock(self,bot,pair,end,as_of):
        """Read held-position evidence on the historical decision clock."""
        if (type(end) is not int or type(as_of) is not int or end%MINUTE
                or not end<=as_of<end+MINUTE or as_of>wall_ms()):
            return None
        market=bot.exchange.markets[pair]
        symbol,launch=market['id'],market['info'].get('onboardDate')
        if type(launch) is not int or not 0<launch<=end or launch%FIVE:
            return None
        proof=self.store.contract_segment(symbol,launch,as_of)
        if (proof is None or proof.open_ms%QUARTER
                or (end-proof.open_ms)//QUARTER<REQUIRED_QUARTERS):
            return None
        close5=end//FIVE*FIVE
        close15=end//QUARTER*QUARTER
        for width,target in ((FIVE,close5),(QUARTER,close15)):
            if self.checkpoint.cursor(symbol,width,proof)<target:
                # Advance only through rows whose original receipts are
                # available on this clock. In particular, never query the venue.
                self.checkpoint.extend(symbol,width,proof,target,as_of)
        read=self.checkpoint.original_clock_sample
        m5=read(symbol,FIVE,proof,close5,as_of)
        m15=read(symbol,QUARTER,proof,close15,as_of)
        previous=read(symbol,QUARTER,proof,close15-QUARTER,as_of)
        if not (m5 and m15 and previous):
            return None
        result,=sample([end],{close5:m5},{close15:m15,close15-QUARTER:previous})
        if not result['known']:
            return None
        return dict(result,origin_ms=proof.open_ms,
                    observed_at_ms=max(x['actual_received_ms'] for x in (m5,m15,previous)))

    def selected_entry(self,bot,pair,end,selection,now,*,authority=None):
        """Current candidate ATR/ER from the same verified 1m-derived frame."""
        market=bot.exchange.markets[pair]
        symbol,launch=market['id'],market['info'].get('onboardDate')
        if type(launch) is not int or launch<=0 or launch%FIVE:
            return None
        proof=self.store.contract_segment(symbol,launch,now)
        if (proof is None or proof.open_ms%QUARTER
                or (end-proof.open_ms)//QUARTER<REQUIRED_QUARTERS):
            return None
        anchor=end-QUARTER
        for width,_ in selection[1:]:
            before=self.checkpoint.cursor(symbol,width,proof)
            if before<anchor:
                self.checkpoint.extend(symbol,width,proof,anchor,now,authority=authority)
        prior=self.checkpoint.sample(symbol,QUARTER,proof,anchor,now)
        if prior is None:
            return None
        inputs=self.checkpoint.apply_selected_quarter(symbol,proof,end,now,selection[1:],authority=authority)
        if inputs is None:
            return None
        m5,m15=inputs[FIVE],inputs[QUARTER]
        result,=sample([end],{end:m5},{end:m15,anchor:prior})
        if not result['known']:
            return None
        return dict(result,origin_ms=proof.open_ms,
                    observed_at_ms=max(x['actual_received_ms'] for x in (m5,m15,prior)))

    def read(self, bot, pair, end, *, allow_fetch=True):
        return self.warm(bot, pair, end, allow_fetch=allow_fetch)[1]


def replay_early(entry, hard, started, bars, features, hour_evidence, tick, buffer, *, first_open=None):
    """Replay only the early phase preceding the archive's 30m and 60m checks."""
    first_open = started if first_open is None else first_open
    if (not bars or started % MINUTE != 0 or first_open not in (started, started+MINUTE)
            or not 0 < hard < entry
            or bars[-1].open_ms + MINUTE >= started + 15*MINUTE
            or len(bars) != len(features)):
        return None
    state = State(entry=entry, hard_stop=hard, entry_E=started, last_E=first_open)
    atr = initial(entry)
    atr = replace(atr, guard=replace(atr.guard, loss=replace(atr.guard.loss, sl=hard)), last_E=first_open)
    for index, (row, feature) in enumerate(zip(bars, features)):
        end = row.open_ms + MINUTE
        if (row.open_ms != first_open+index*MINUTE or feature is None or feature['E'] != end
                or feature['known'] is not True or row.op <= buffer):
            return None
        bar = Bar(end, row.op, row.high, row.low, row.close)
        state, action = transport('MID_4_6_08_16', 'INTRA_WEAK', state, bar,
                                  published=Published(), atr=atr, hour=hour_evidence(end), original=None)
        if action['reason'] != 'HOLD' or not state.held:
            return None
        atr, _ = close_update(
            atr, E=end, close=row.close, high=row.high, atr15=feature['loss_atr15'],
            atr5=feature['guard_atr5'], mult=feature['guard_multiplier'], er=feature['signed_er'],
            previous_er=feature['previous_signed_er'], tick=tick, boundary=buffer,
            source15=feature['source_at15'], source5=feature['source_at5'],
            source_er=feature['source_at_er'], known=True)
        state = replace(state, passed_stage=ceil_tick(state.passed_stage,tick) if state.passed_stage else 0.)
        # Subset where maturity and both original queued exits have no predecessor.
        if atr.pending or atr.guard.loss.author_armed or atr.published or state.passed_stage or state.pending:
            return None
    return state, atr


def archived_half_window(entered):
    return ((entered + FIVE - 1)//FIVE)*FIVE + 2*FIVE
