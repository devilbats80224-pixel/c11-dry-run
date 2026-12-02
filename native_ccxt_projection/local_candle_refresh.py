"""Adapter for Freqtrade candle refresh: local 5m/15m views from admitted 1m."""
from math import isfinite
from pandas import DataFrame, to_datetime
from freqtrade.enums import CandleType
from causal_bars import ClosedBar, FIVE, MINUTE, QUARTER
from closed_minute_basis import project_closed_minutes

WIDTHS = {'5m': FIVE, '15m': QUARTER}
COLUMNS = ('date', 'open', 'high', 'low', 'close', 'volume')

def _exact_direct_15m(frame, start, end):
    if not isinstance(frame,DataFrame) or frame.empty or not set(COLUMNS)<=set(frame.columns):
        return None
    dt=to_datetime(frame['date'],utc=True,errors='coerce')
    if dt.isna().any() or not dt.is_monotonic_increasing or not dt.is_unique:
        return None
    millis=tuple(t.value//1000000 for t in dt)
    required=tuple(range(start,end,QUARTER))
    if not required or millis[-len(required):]!=required:
        return None
    result=frame.loc[:,list(COLUMNS)].tail(len(required)).copy()
    try:
        for op,hi,lo,close,vol in result.iloc[:,1:].itertuples(index=False,name=None):
            if (not all(isfinite(x) for x in (op,hi,lo,close,vol))
                    or not 0<lo<=min(op,close)<=max(op,close)<=hi or vol<0):
                return None
    except (TypeError,ValueError):
        return None
    return result


def _only_terminal_minute_missing(store, symbol, start, end, observed):
    # A legacy wider candle does not establish minute coverage. Only defer the
    # backup when the stored, admitted minutes before the terminal one are
    # exact and contiguous. The shared native owner still owns the refill.
    terminal = end - MINUTE
    if terminal <= start or store.range(symbol, MINUTE, terminal, end, observed):
        return False
    prefix = store.range(symbol, MINUTE, start, terminal, observed)
    return (len(prefix) == (terminal - start) // MINUTE
            and all(row.open_ms == start + i * MINUTE for i, row in enumerate(prefix)))


def _active_closed_15m(store,symbol,start,end,observed,owned=lambda:(),owned_minutes=lambda:()):
    # One scan of admitted rows for this symbol/as-of. Don't reuse another
    # contract or promote a wider backup row to one of its minutes.
    sql=('SELECT open_ms,received_ms,op,high,low,close,volume,quote FROM candle '
         'WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<? AND received_ms<=?')
    def read(width):
        return {r[0]:ClosedBar(*r) for r in store.db.execute(sql,(symbol,width,start,end,observed))}
    if start>=end or start<0:
        return (),False,False
    minutes=read(MINUTE)
    if len(minutes)<(end-start)//MINUTE:
        for row in owned_minutes():
            if (start<=row.open_ms<end and row.open_ms%MINUTE==0 and row.received_ms<=observed
                    and row.valid(MINUTE)):
                minutes.setdefault(row.open_ms,row)
    if len(minutes)==(end-start)//MINUTE:
        local=project_closed_minutes(_MinuteView(minutes),symbol,QUARTER,start,end,observed)
        if local:
            return local,False,False
    backup=read(QUARTER)
    selected={}
    direct=False
    for t in range(start,end,QUARTER):
        projected=project_closed_minutes(_MinuteView(minutes),symbol,QUARTER,t,t+QUARTER,observed)
        if projected:
            selected[t]=projected[0]
        elif t in backup and backup[t].valid(QUARTER):
            selected[t]=backup[t]
            direct=True
    if len(selected)!=(end-start)//QUARTER:
        for row in owned():
            if (row.open_ms not in selected and start<=row.open_ms<end and row.received_ms<=observed
                    and row.valid(QUARTER)):
                selected[row.open_ms]=row
                direct=True
    need_terminal=(end-MINUTE not in minutes and
                   all(t in minutes for t in range(end-QUARTER,end-MINUTE,MINUTE)))
    opens=range(start,end,QUARTER)
    return (tuple(selected[t] for t in opens) if all(t in selected for t in opens) else ()),direct,need_terminal


class _MinuteView:
    def __init__(self,rows):
        self.rows=rows

    def range(self,_symbol,width,start,end,_as_of):
        return tuple(self.rows[t] for t in range(start,end,width) if t in self.rows)


def refresh_with_local_basis(*, native_refresh, cache_view, store, market_id, now_ms,
                             pair_list, since_ms=None, cache=True, drop_incomplete=None,
                             allow_native_15m_fallback=False, provenance=None,
                             fallback_cache=None, due_terminal=None, owned_backup_due=None, authenticated_quarters=None,
                             authenticated_minutes=None):
    """Prefer admitted 1m; optionally use a separate noncanonical 15m frame.

    Never use a wider fallback for 5m or promote it to raw 1m, history state
    or a sufficient entry decision. Existing strategy gates remain in force.
    """
    observed = now_ms()
    local = {}
    other = []
    fallback = {}
    if provenance is not None:
        provenance.clear()
    for key in dict.fromkeys(pair_list):
        pair, timeframe, candle_type = key
        if candle_type != CandleType.FUTURES or timeframe not in WIDTHS:
            other.append(key)
            continue
        width = WIDTHS[timeframe]
        end = observed // width * width
        start = end - 260 * width
        if since_ms is not None:
            start = max(start, (since_ms + width - 1) // width * width)
        symbol = market_id(pair)
        direct_local=False
        active_exact=(owned_backup_due is not None and allow_native_15m_fallback
                      and timeframe=='15m' and symbol and start<end)
        if active_exact:
            def original_verified():
                return (authenticated_quarters(pair,symbol,start,end,observed)
                        if callable(authenticated_quarters) else ())
            def original_verified_minutes():
                return (authenticated_minutes(pair,symbol,start,end,observed)
                        if callable(authenticated_minutes) else ())
            bars,direct_local,need_terminal=_active_closed_15m(
                store,symbol,start,end,observed,original_verified,original_verified_minutes)
            if not bars:
                if cache:
                    cache_view.pop(key,None)
                if need_terminal and due_terminal is not None:
                    due_terminal.add((pair,symbol,end))
                stamped=(pair,symbol,end)
                owned_backup_due[stamped]=min(start,owned_backup_due.get(stamped,start))
                continue
        else:
            bars = project_closed_minutes(store, symbol, width, start, end, observed)
        if bars is None:
            # No fabricated gap fill and no reuse of a prior-boundary frame.
            # Release acceptance must verify the caller's missing-data behavior.
            if cache:
                cache_view.pop(key,None)
            if allow_native_15m_fallback and timeframe == '15m' and symbol and start < end:
                if _only_terminal_minute_missing(store, symbol, start, end, observed):
                    if due_terminal is not None:
                        due_terminal.add((pair, symbol, end))
                else:
                    fallback[key]=(start,end)
            continue
        frame = DataFrame(
            ((r.open_ms,r.op,r.high,r.low,r.close,r.volume) for r in bars),
            columns=COLUMNS,
        )
        frame['date'] = to_datetime(frame['date'], unit='ms', utc=True)
        if cache:
            cache_view[key] = frame
        local[key] = frame
        if provenance is not None:
            provenance[key]='direct_15m_fallback' if direct_local else 'closed_1m_projection'
        if fallback_cache is not None:
            fallback_cache.pop(key,None)
    existing = native_refresh(other,since_ms=since_ms,cache=cache,drop_incomplete=drop_incomplete) if other else {}
    if fallback_cache is not None:
        active=set(fallback)
        for key in list(fallback_cache):
            if key not in active or fallback_cache[key][:2]!=fallback[key]:
                del fallback_cache[key]
    requested=[key for key in fallback if fallback_cache is None or key not in fallback_cache]
    direct=native_refresh(requested,since_ms=since_ms,cache=False,drop_incomplete=True) if requested else {}
    for key,(start,end) in fallback.items():
        cached=fallback_cache.get(key) if fallback_cache is not None else None
        frame=cached[2] if cached is not None else _exact_direct_15m(direct.get(key),start,end)
        if frame is None:
            continue
        if fallback_cache is not None:
            fallback_cache[key]=(start,end,frame)
        if cache:
            cache_view[key]=frame
        if provenance is not None:
            provenance[key]='direct_15m_fallback'
        local[key]=frame
    return {**existing, **local}
