"""Offline research adapter only; no runtime dispatch, trade, or quote authority.

Reuse the original native causal store and price inputs; never patch the
installed runtime or infer unavailable five-minute data.
"""
from dataclasses import dataclass
from causal_bars import ClosedBar,FIVE
from closed_minute_basis import project_closed_minutes
from live_signal_evidence import read_seeded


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
