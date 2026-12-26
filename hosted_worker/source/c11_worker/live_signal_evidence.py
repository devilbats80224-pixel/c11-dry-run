"""Archived signal and route evidence evaluated only over readable native inputs."""
from dataclasses import dataclass
from decimal import Decimal
import math
import sqlite3

import numpy as np
import pandas as pd

from archived_routes import SweepBasis
from causal_exit_basis import NativeHoldingEvidence
from bridge_protocol import Refused
from causal_bars import ClosedBar,FIVE,MINUTE,QUARTER
from closed_minute_basis import project_closed_minutes
from nw_signals import calculate as nw
from archive_ewo import State
from archive_zero import calculate as zero
from archive_weak import archived_weak
from observer_rpc import now_ms
from oi_deficit import read_owned_oi_tape


def array_clock(rows,width):
    return np.asarray([r.open_ms+width for r in rows],dtype=np.int64)


def prices(rows):
    return tuple((r.op,r.high,r.low,r.close) for r in rows)


def read_seeded(store,symbol,origin,width,end,as_of):
    if origin%width or (end-origin)//width<260:
        return ()
    native=store.listing_range(symbol,width,origin,end,as_of)
    if native or width!=FIVE or not 0<origin<end<=as_of or end%FIVE:
        return native
    # A native retained bootstrap intentionally installs the recurrent seed
    # and its closed quarter proof, not duplicate 5m market rows.
    if not store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                            "AND name='retained_bootstrap_contract'").fetchone():
        return ()
    binding=store.db.execute('SELECT listing_ms FROM retained_bootstrap_contract '
                             'WHERE symbol=? AND start_ms=? AND proven_ms<=?',
                             (symbol,origin,as_of)).fetchone()
    if binding is None or type(binding[0]) is not int or not 0<binding[0]<origin:
        return ()
    proof=store.contract_segment(symbol,binding[0],as_of)
    if proof is None or proof.open_ms!=origin:
        return ()
    output=[]
    for start in range(origin,end,260*QUARTER):
        stop=min(end,start+260*QUARTER)
        rows=project_closed_minutes(store,symbol,FIVE,start,stop,as_of)
        if rows is None:
            return ()
        output.extend(rows)
    return tuple(output)


@dataclass(frozen=True)
class SeededSignalPrice:
    """Read-only signal price. No volume/quote sizing or funding authority."""
    symbol: str
    open_ms: int
    received_ms: int
    op: float
    high: float
    low: float
    close: float
    direct_received_ms: int | None
    projected_received_ms: int | None


def read_seeded_signal_prices(store,symbol,origin,end,as_of):
    """Explicit 5m price-only seam; generic read_seeded stays unchanged.

    A retained proof may have a contiguous combination of independent direct
    5m rows and exact complete-minute projections. Where both are received,
    price and volume must agree exactly; quote is intentionally NOT inferred,
    compared with tolerances, or returned. Earlier validated source receipt
    can independently support the same price; both receipt clocks are kept.
    """
    if (type(symbol) is not str or not symbol
            or any(type(t) is not int for t in (origin,end,as_of))
            or not 0<origin<end<=as_of or origin%FIVE or end%FIVE
            or (end-origin)//FIVE<260):
        return ()
    # Every input must be independently read for the requested exact symbol.
    # Generic native path remains the authority for an ordinary genesis
    # sequence; mixed signals only extend the proven retained-source route.
    original=read_seeded(store,symbol,origin,FIVE,end,as_of)
    segment=store.segment(symbol)
    if (segment is None or segment.symbol!=symbol or segment.open_ms!=origin
            or segment.proven_at_ms>as_of):
        return ()
    retained=False
    if store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='retained_bootstrap_contract'").fetchone():
        binding=store.db.execute('SELECT listing_ms FROM retained_bootstrap_contract '
                                 'WHERE symbol=? AND start_ms=? AND proven_ms<=?',
                                 (symbol,origin,as_of)).fetchone()
        if binding is not None:
            if type(binding[0]) is not int or not 0<binding[0]<origin:
                return ()
            proof=store.contract_segment(symbol,binding[0],as_of)
            retained=proof==segment
            if not retained:
                return ()
    if not original and not retained:
        return ()
    output=[]
    for t in range(origin,end,FIVE):
        direct=store.range(symbol,FIVE,t,t+FIVE,as_of)
        projected=project_closed_minutes(store,symbol,FIVE,t,t+FIVE,as_of)
        if direct is None:
            return ()
        if projected is None:
            projected=()
        for rows in (direct,projected):
            if (type(rows) is not tuple or len(rows)>1
                    or (rows and (type(rows[0]) is not ClosedBar
                        or rows[0].open_ms!=t or not rows[0].valid(FIVE)
                        or rows[0].received_ms>as_of))):
                return ()
        d=direct[0] if direct else None
        p=projected[0] if projected else None
        if d is not None and p is not None and (
                (d.op,d.high,d.low,d.close,d.volume)!=(p.op,p.high,p.low,p.close,p.volume)):
            return ()
        if not retained and original:
            # Do not substitute a projected bucket at an ordinary genesis.
            i=(t-origin)//FIVE
            if d is None or i>=len(original) or d!=original[i]:
                return ()
        if d is None and p is None:
            return ()
        selected=min((r for r in (d,p) if r is not None),key=lambda r:r.received_ms)
        output.append(SeededSignalPrice(symbol,t,selected.received_ms,
            selected.op,selected.high,selected.low,selected.close,
            d.received_ms if d is not None else None,p.received_ms if p is not None else None))
    # A concurrent source scope replacement cannot be accepted.
    if store.segment(symbol)!=segment or (retained and store.contract_segment(symbol,binding[0],as_of)!=segment):
        return ()
    return tuple(output)


def nw_flags(rows,width):
    closes=np.asarray([r.close for r in rows],float)
    result=nw(pd.DataFrame({'close':closes}))
    known=result.nw_known.to_numpy(bool)
    raw=result.nw_bullish_rebound.to_numpy(bool)&known
    signal=raw if width==FIVE else raw&(closes>np.r_[np.nan,closes[:-1]])
    ends=array_clock(rows,width)
    return ends,known,set(map(int,ends[signal]))


def alternate_events(rows,required):
    """Same EWO/ZL primary archive seeds and warm-up convergence checks."""
    if not required:
        return ()
    if len(rows)<701:
        return None
    hrs=pd.DataFrame(prices(rows),columns=['open','high','low','close'])
    hrs['date']=pd.to_datetime([r.open_ms for r in rows],unit='ms',utc=True)
    end=array_clock(rows,QUARTER)
    exact=zero(hrs)
    short=zero(hrs.iloc[100:].reset_index(drop=True)).set_index('clock')
    if not np.array_equal(exact.clock.to_numpy(),end):
        return None
    long_state,short_state=State(),State()
    events=[]
    pending=set(required)
    for i,r in enumerate(rows):
        allowed=long_state.flags(r.close)[0]
        long_state.commit(r.close)
        again=False
        if i>=100:
            again=short_state.flags(r.close)[0]
            short_state.commit(r.close)
        stamp=int(end[i])
        if stamp not in pending:
            continue
        if i<700 or allowed!=again or stamp not in short.index:
            return None
        x,y=exact.iloc[i],short.loc[stamp]
        if ((x.big,x.small,x.trend)!=(y.big,y.small,y.trend)
                or any(not (math.isfinite(x[k]) and math.isfinite(y[k]) and
                       abs(x[k]-y[k])<=abs(x[k])*1e-8) for k in ('basis','volatility'))):
            return None
        pending.remove(stamp)
        if allowed or x.big or x.small:
            events.append(stamp)
    return tuple(events) if not pending else None


def owned_priority(bot,trade):
    """Existing local hard/cancel evidence can veto, regardless of market history."""
    if not bot.native_paper_exchange() or not bot.entry_journal.owns(trade):
        return 'NATIVE_CAMPAIGN_UNKNOWN'
    if not trade.is_open or trade.is_short or trade.has_open_orders:
        return 'NATIVE_PENDING_ORDER_OR_POSITION_UNKNOWN'
    if not bot.hard_guard.trim_can_resume(bot.campaign(trade)):
        return 'NATIVE_HARD_INTENT_HAS_PRIORITY'
    return 'NATIVE_HARD_CHECK_ONLY'


def _sweep_quarter_seed(store,symbol,listing,proof,end,as_of,required):
    """Read until the archived predicates converge or a real hole is encountered."""
    if (proof is None or type(listing) is not int or not 0<listing<proof.open_ms<=end<=as_of
            or end%QUARTER or store.contract_segment(symbol,listing,as_of)!=proof
            or not required or any(type(E) is not int or E%QUARTER or not listing<E<=end
                                   for E in required)):
        return (),None,None
    floor=((listing+QUARTER-1)//QUARTER)*QUARTER
    cursor=end
    known=()
    deficit=None
    # 260 is the existing storage projection page size, not a strategy
    # horizon. On each earlier page recheck the same archived convergence.
    while cursor>floor:
        start=max(floor,cursor-260*QUARTER)
        chunk=store.strategy_quarters(symbol,start,cursor,as_of)
        if not chunk:
            chunk=project_closed_minutes(store,symbol,QUARTER,start,cursor,as_of)
        stop_at_gap=False
        if not chunk:
            suffix=[]
            for right in range(cursor,start,-QUARTER):
                selected=store.strategy_quarters(symbol,right-QUARTER,right,as_of)
                if not selected:
                    selected=project_closed_minutes(store,symbol,QUARTER,right-QUARTER,right,as_of)
                if not selected:
                    deficit=(right-QUARTER,right)
                    stop_at_gap=True
                    break
                suffix.append(selected[0])
            chunk=tuple(reversed(suffix))
        if not chunk:
            break
        known=(*chunk,*known)
        alternate=alternate_events(known,required)
        if alternate is not None:
            return known,alternate,None
        if stop_at_gap:
            break
        cursor=start
    return known,None,deficit


def read_sweep_quarter_seed(store,symbol,listing,proof,end,as_of,required):
    rows,events,_=_sweep_quarter_seed(store,symbol,listing,proof,end,as_of,required)
    return rows,events


def sweep_quarter_deficit(store,symbol,listing,proof,end,as_of,required):
    """The next missing, closed quarter; not an order or a new warmup cap."""
    return _sweep_quarter_seed(store,symbol,listing,proof,end,as_of,required)[2]


class RuntimeRouteEvidence:
    def __init__(self,observer):
        self.observer=observer
        self.holding=NativeHoldingEvidence(self.weak_status)

    def sweep(self,bot,pair,as_of):
        end=as_of//FIVE*FIVE
        if not end<=as_of<end+MINUTE:
            return None
        market=bot.exchange.markets[pair]
        symbol=market['id']
        candidate=bot.feed.candidate(pair)
        if candidate is None or candidate.symbol!=symbol or not bot.observed_ranked(candidate):
            return None
        tape,missing=read_owned_oi_tape(bot.position_observer.store,symbol,end,as_of)
        start=tape.episode(end) if not missing else None
        if start is None:
            return None
        # All prices and their receipts must already be in the native store.
        # Matching slices may not be downloaded now to backfill absence at E.
        store=bot.policy.bars
        listing=market['info'].get('onboardDate')
        origin=store.contract_segment(symbol,listing,as_of) if type(listing) is int else None
        last15=end//QUARTER*QUARTER
        if origin is None:
            return None
        r5=read_seeded_signal_prices(store,symbol,origin.open_ms,end,as_of)
        r1=store.range(symbol,MINUTE,start-10*MINUTE,end,as_of)
        if not r5 or not r1:
            return None
        eligible=tuple(range(start,end+FIVE,FIVE))
        expected15=tuple(k for k in eligible if k%QUARTER==0)
        if origin.open_ms!=listing and expected15:
            r15,alternate=read_sweep_quarter_seed(store,symbol,listing,origin,last15,as_of,expected15)
        else:
            r15=read_seeded(store,symbol,origin.open_ms,QUARTER,last15,as_of)
            alternate=alternate_events(r15,expected15)
        if not r15 or alternate is None or alternate:
            return None
        e5,k5,raw5=nw_flags(r5,FIVE)
        e15,k15,long15=nw_flags(r15,QUARTER)
        if (not k5[(e5>=start)&(e5<=end)].all()
                or not k15[(e15>=start)&(e15<=end)].all()):
            return None
        if any(t in raw5 or t in long15 for t in eligible):
            return None
        windows=dict(eligible=eligible,origin={t:start for t in eligible},r5=raw5,l15=long15,
                     t5=e5,t15=e15,k5=k5,k15=k15,t=array_clock(r1,MINUTE),p=np.asarray(prices(r1)))
        if now_ms()>=end+MINUTE:
            return None
        # Reuse the pinned sweep prefix to identify the three exact source clocks.
        from sweep_pulses import pulses
        found=pulses(windows,e15,np.asarray(prices(r15)),finish=end)
        if len(found)!=1 or found[0][0]!=end:
            return None
        _,_,sweep,*_=found[0]
        points={}
        for t in (start,sweep,end):
            ratio=tape.ratio(t)
            if ratio is None or ratio<Decimal('.20'):
                return None
            points[t]=ratio*100
        ten=tuple((r.open_ms+MINUTE,r.high,r.low,r.close) for r in r1[-10:])
        needed=store.range(symbol,FIVE,last15-6*FIVE,last15,as_of)
        quote=None
        if needed:
            quote=dict(previous=float(sum(r.quote for r in needed[:3])),
                       current=float(sum(r.quote for r in needed[3:])),
                       previous_end=last15-QUARTER,current_end=last15)
        return SweepBasis(symbol,start,end,now_ms(),windows,tuple(map(int,e15)),prices(r15),
                          (),end,'ABSENT_VERIFIED',points,r5[-1].close,ten,quote)

    def weak_status(self,bot,pair,entry,since,end,*,as_of=None):
        age=end-since
        if age<60*MINUTE or age%(30*MINUTE):
            return 'NOT_SCHEDULED'
        symbol=bot.exchange.markets[pair]['id']
        as_of=end if as_of is None else as_of
        one=bot.policy.bars.range(symbol,MINUTE,end-MINUTE,end,as_of)
        if not one:
            return None
        if one[0].close>=entry:
            return 'KNOWN_FALSE_PRICE'
        five=bot.policy.bars.range(symbol,FIVE,end-12*FIVE,end,as_of)
        if not five:
            return None
        pair=self.observer.weak(symbol,end)
        clocks={t:q for t,q,_ in pair} if pair else {}
        return archived_weak(symbol,entry,since,end,one[0].close,
            {symbol:(array_clock(five,FIVE),np.asarray([r.high for r in five]),np.asarray([r.quote for r in five]))},
            {(symbol,k):q for k,q in clocks.items()})

    def exit(self,bot,trade,current_bar):
        if owned_priority(bot,trade)!='NATIVE_HARD_CHECK_ONLY':
            return None
        try:
            return self.holding.read(bot,trade,current_bar)
        except sqlite3.Error as error:
            raise Refused('C11_HOLDING_LEDGER_UNAVAILABLE') from error
