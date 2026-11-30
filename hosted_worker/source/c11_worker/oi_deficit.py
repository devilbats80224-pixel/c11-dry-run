"""Plan exact closed USD OI evidence deficits, never make a trade decision."""
from decimal import Decimal

from closed_oi_value import ClosedOiValue, DAY, FIVE


def missing_oi_at(symbol, decision, as_of, facts):
    if (type(symbol) is not str or not symbol.endswith('USDT')
            or type(decision) is not int or type(as_of) is not int
            or decision <= DAY+FIVE or decision % FIVE or decision > as_of):
        raise ValueError('C11_ORIGINAL_OI_DEFICIT_SCOPE')
    return _missing(ClosedOiValue(symbol, as_of, facts), decision)


def _missing(tape, decision):
    clock=decision
    while clock>DAY+FIVE:
        spot=clock-FIVE
        base=spot-DAY
        missing=tuple(p for p in (base,spot) if p not in tape.values)
        if missing:
            return missing
        if tape.ratio(clock)<Decimal('.20'):
            # The current condition is false, or a prior negative establishes
            # the onset for a positive episode. No older requests are needed.
            return ()
        clock-=FIVE
    return ()



def read_owned_oi_tape(store, symbol, decision, as_of):
    """Read bounded SQLite ranges until the true negative or first real gap."""
    if (type(symbol) is not str or not symbol.endswith('USDT')
            or type(decision) is not int or type(as_of) is not int
            or decision <= DAY+FIVE or decision % FIVE or decision > as_of):
        raise ValueError('C11_ORIGINAL_OI_DEFICIT_SCOPE')
    oldest, facts = decision, []
    while oldest > FIVE:
        end = oldest - FIVE
        oldest = max(FIVE, end - 499 * FIVE)
        facts.extend(store.usd_oi_as_of(symbol, oldest, end, as_of))
        tape = ClosedOiValue(symbol, as_of, facts)
        missing = _missing(tape, decision)
        if not missing or min(missing) >= oldest:
            return tape, missing
    tape = ClosedOiValue(symbol, as_of, facts)
    return tape, _missing(tape, decision)
