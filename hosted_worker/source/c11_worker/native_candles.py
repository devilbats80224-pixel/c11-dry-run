"""Record only Binance's actual closed data and local receipt times."""
import time

from bridge_protocol import Refused, need
from causal_bars import ClosedBar, MINUTE, FIVE, QUARTER, HOUR
from c11_primary_decision_seam_v1.rpd5_producer import SegmentStart
from c11_nw15_primary_signal_port_v1.primary15 import WARM as NW_WARM

INTERVALS = {MINUTE: '1m', FIVE: '5m', QUARTER: '15m', HOUR: '1h'}


class NativeCandles:
    def __init__(self, store):
        self.store = store
        self.filled = set()
        self.filled_nw_lanes = set()
        self.rpd_filled = set()

    def query(self, bot, symbol, width, start, end, limit, *, contiguous=False, primary_pull=False,
              fallback_lease_ns=None,fallback_close=None):
        owned=getattr(bot,'_c11_owned_data_lane',None)
        if (primary_pull and owned is not None and
                owned.covers_native_public(symbol,width,start,end,limit)):
            # Let existing feature callers report unavailable until owner commit;
            # never repeat an already reserved/issued exact public request.
            raise Refused('C11_PRIMARY_OWNER_PUBLIC_PENDING')
        requested = time.time_ns() // 1_000_000
        need(0 < limit <= 1500 and end <= requested, 'C11_PUBLIC_KLINE_SCOPE')
        if fallback_lease_ns is not None:
            close=end if fallback_close is None else fallback_close
            if fallback_close is not None:
                need(type(close) is int and width==MINUTE and close%QUARTER==0
                     and close-QUARTER<=start<end<=close,'C11_EXACT_PRIMARY_FALLBACK_SCOPE')
            need(close<=requested<close+MINUTE and time.monotonic_ns()<fallback_lease_ns,
                 'C11_PRIMARY_NATIVE_FALLBACK_EXPIRED')
        raw = bot.exchange._api.fapiPublicGetKlines(
            dict(symbol=symbol, interval=INTERVALS[width], startTime=start, endTime=end - 1, limit=limit))
        receipt = time.time_ns() // 1_000_000
        need(type(raw) is list and len(raw) <= limit and receipt >= requested, 'C11_PUBLIC_KLINE_RESPONSE')
        rows = []
        for row in raw:
            opening = int(row[0])
            need(start <= opening < end and int(row[6]) == opening + width - 1,
                 'C11_PUBLIC_KLINE_CLOCK')
            if opening + width <= requested:
                rows.append(ClosedBar(opening, receipt, *(float(x) for x in row[1:6]), float(row[7])))
        need(all(a.open_ms < b.open_ms for a,b in zip(rows, rows[1:])), 'C11_PUBLIC_KLINE_ORDER')
        if contiguous:
            need(bool(rows) and all(row.open_ms == start+i*width for i,row in enumerate(rows)),
                 'C11_RPD_HISTORY_GAP')
        self.store.record(symbol, width, rows)
        return rows, receipt

    @staticmethod
    def market(bot,pair,symbol):
        market=bot.exchange.markets.get(pair)
        need(market is not None and market['id']==symbol and market['symbol']==pair
             and market['active'] is True and market['swap'] is True and market['linear'] is True
             and market['settle']==market['quote']=='USDT','C11_NATIVE_MARKET_ID')
        return market

    def refill_due_terminal_minute(self,bot,candidate,end):
        pair,symbol=candidate.pair,candidate.symbol
        self.market(bot,pair,symbol)
        now=time.time_ns()//1_000_000
        opened=end-MINUTE
        if (not end<=now<end+MINUTE
                or self.store.range(symbol,MINUTE,opened,end,now)):
            return
        owned=getattr(bot,'_c11_owned_data_lane',None)
        if owned is None:
            return
        # The original owner may already hold a larger terminal receipt.
        coverage=getattr(owned,'covers_native_minute_interval',None)
        if ((callable(coverage) and coverage(symbol,opened,end))
                or owned.covers_native_public(symbol,MINUTE,opened,end,1)):
            return
        self.query(bot,symbol,MINUTE,opened,end,1,primary_pull=True,
                   fallback_lease_ns=candidate.expires_ns)

    def _refill_nw_terminal_gaps(self,bot,owned,candidate,end):
        start=end-QUARTER
        tried=set()
        coverage=getattr(owned,'covers_native_minute_interval',None)
        while True:
            now=time.time_ns()//1_000_000
            if (not end<=now<end+MINUTE or time.monotonic_ns()>=candidate.expires_ns
                    or not bot.observed_ranked(candidate)):
                break
            present={row[0] for row in self.store.db.execute(
                'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? '
                'AND open_ms<? AND received_ms<=?',(candidate.symbol,MINUTE,start,end,now))}
            missing=[t for t in range(start,end,MINUTE) if t not in present and t not in tried
                     and not (callable(coverage) and coverage(candidate.symbol,t,t+MINUTE))]
            if not missing:
                break
            first=missing[0]
            tip=first+MINUTE
            for opened in missing[1:]:
                if opened!=tip:
                    break
                tip+=MINUTE
            tried.update(range(first,tip,MINUTE))
            self.query(bot,candidate.symbol,MINUTE,first,tip,(tip-first)//MINUTE,primary_pull=True,
                       fallback_lease_ns=candidate.expires_ns,fallback_close=end)
        return bool(self.store.range(candidate.symbol,MINUTE,start,end,time.time_ns()//1_000_000))

    def update_nw(self,bot,pair,symbol,end):
        self.market(bot,pair,symbol)
        key=pair,end
        if key in self.filled:
            return
        self.filled={x for x in self.filled if x[1]>=end-QUARTER}
        owned=getattr(bot,'_c11_owned_data_lane',None)
        if owned is None:
            # Preserve original disabled-path behavior unchanged.
            self.filled.add(key)
            self.query(bot,symbol,QUARTER,end-NW_WARM*QUARTER,end,NW_WARM,primary_pull=True)
            self.query(bot,symbol,MINUTE,end-30*MINUTE,end,30,primary_pull=True)
            return
        self.filled_nw_lanes={x for x in self.filled_nw_lanes if x[1]>=end-QUARTER}
        waiting=False
        minute_waiting=False
        # This independent fallback only needs the exact terminal quarter
        # to produce a closed 15m price. Broader RPD history belongs to the
        # authenticated original data owner and retains its own horizon.
        for width,count in ((MINUTE,QUARTER//MINUTE),(QUARTER,NW_WARM)):
            start=end-count*width
            lane=pair,end,width
            if lane in self.filled_nw_lanes:continue
            now=time.time_ns()//1_000_000
            # CausalBars.range requires a complete contiguous canonical span,
            # with actual persisted receipts no later than the observed as-of.
            # Previously complete rows need no duplicate wire.
            if self.store.range(symbol,width,start,end,now):
                self.filled_nw_lanes.add(lane)
                continue
            if owned.covers_native_public(symbol,width,start,end,count):
                waiting=True
                if width==MINUTE:
                    minute_waiting=True
                continue
            if not end<=now<end+MINUTE:
                waiting=True
                continue
            candidate=next((x for x in bot.feed.latest_owner_observation
                            if x.pair==pair and x.symbol==symbol and time.monotonic_ns()<x.expires_ns),None)
            if candidate is None or not bot.observed_ranked(candidate):
                waiting=True
                continue
            if width==QUARTER:
                from closed_minute_basis import project_closed_minutes
                quarters=project_closed_minutes(self.store,symbol,width,start,end,now)
                if quarters is not None:
                    # The already admitted minute basis is sufficient. Canonical
                    # record refuses a disagreement; never overwrite it or ask
                    # the network to adjudicate an already available projection.
                    def still_current():
                        return (end<=time.time_ns()//1_000_000<end+MINUTE
                                and time.monotonic_ns()<candidate.expires_ns
                                and any(row is candidate for row in bot.feed.latest_owner_observation))
                    self.store.record_owner_primary_batch(
                        symbol,((MINUTE,()),(FIVE,()),(QUARTER,quarters)),still_current)
                    self.filled_nw_lanes.add(lane)
                    continue
                if minute_waiting:
                    # An already-owned terminal receipt can complete our 1m
                    # basis. Defer only if all earlier minutes are present;
                    # legitimate absence farther back still allows backup.
                    old_end=end-QUARTER
                    have,=self.store.db.execute(
                        'SELECT count(*) FROM candle WHERE symbol=? AND width=? AND open_ms>=? '
                        'AND open_ms<? AND received_ms<=?',(symbol,MINUTE,start,old_end,now)).fetchone()
                    if have==(old_end-start)//MINUTE:
                        continue
            if width==MINUTE:
                if self._refill_nw_terminal_gaps(bot,owned,candidate,end):
                    self.filled_nw_lanes.add(lane)
                else:
                    # A valid short response keeps only observed data. The
                    # next tick retries what is still absent and unowned.
                    waiting=True
                    minute_waiting=True
                continue
            self.query(bot,symbol,width,start,end,count,primary_pull=True,
                       fallback_lease_ns=candidate.expires_ns)
            if self.store.range(symbol,width,start,end,time.time_ns()//1_000_000):
                self.filled_nw_lanes.add(lane)
            else:
                waiting=True
        if waiting:
            raise Refused('C11_PRIMARY_OWNER_PUBLIC_PENDING')
        self.filled.add(key)

    def update_rpd(self,bot,pair,symbol,end):
        market=self.market(bot,pair,symbol)
        launch=market['info'].get('onboardDate')
        if type(launch) is not int or launch<=0 or launch%FIVE or launch>=end:
            return None
        now=time.time_ns()//1_000_000
        existing=self.store.segment(symbol)
        proof=self.store.contract_segment(symbol,launch,now) if existing is not None else None
        need(existing is None or proof is not None,'C11_RPD_GENESIS_CHANGED')
        state=self.store.rpd_progress(symbol,end,now) if proof is not None else None
        if state is not None and state.next_open==end:
            return state
        first=state.next_open if state is not None else proof.open_ms if proof is not None else launch
        # The local checkpoint may catch up one page per loop. Network only
        # fills a genuinely recent tail or a genuinely recent listing origin.
        count=(end-first)//FIVE
        key=pair,end
        if not 0<count<=499 or key in self.rpd_filled:
            return state
        self.rpd_filled={x for x in self.rpd_filled if x[1]>=end-QUARTER}
        owned=getattr(bot,'_c11_owned_data_lane',None)
        if owned is None:self.rpd_filled.add(key)  # exact disabled/original path
        rows,receipt=self.query(bot,symbol,FIVE,first,end,count,contiguous=True,primary_pull=True)
        if owned is not None:self.rpd_filled.add(key)
        if proof is None and rows[0].open_ms==launch:
            self.store.set_segment(SegmentStart(symbol,launch,receipt))
        return self.store.rpd_progress(symbol,end,receipt)

    def update_entry_hour(self,bot,symbol,end):
        hour_end=end//HOUR*HOUR
        self.query(bot,symbol,HOUR,hour_end-2*HOUR,hour_end,2)
