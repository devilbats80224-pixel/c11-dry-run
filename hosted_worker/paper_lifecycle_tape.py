"""Analytic synthetic market tape, solely for the network-denied paper CI."""
from decimal import Decimal
from c11_closed5_rejected_break_port_v1.rejected_break import ClosedMinute
from c11_nw15_primary_signal_port_v1.primary15 import Candle15
from c11_primary_decision_seam_v1.primary_seam import BoundOI, MinuteInput, Rpd5, Scope, decide
from c11_primary_decision_seam_v1.exact_rpd5_join import ClosedRpdState

Q = 900_000
M = 60_000


def known_positive_inputs(symbol, end, received, reference=None):
    """Warm rising curve with a one-quarter dip and a last-bar rebound."""
    assert end % Q == 0 and end <= received < end+M
    prices = [100 + i/5 + i*i/2000 for i in range(280)]
    prices[-2] -= 25
    price = round(prices[-1], 3) if reference is None else reference
    prices = [x/ prices[-1] * price for x in prices]
    prices[-1] = price
    quarters = tuple(Candle15(end-(len(prices)-i)*Q, p,
                              received if i == len(prices)-1 else end-(len(prices)-i-1)*Q)
                     for i,p in enumerate(prices))
    minutes = tuple(MinuteInput(symbol, received, ClosedMinute(end-i*M, price*1.001, price*.999, price))
                    for i in range(9,-1,-1))
    scope = Scope(symbol, end)
    inputs = dict(scope=scope, candle_symbol=symbol, candles15=quarters, minutes=minutes,
                  oi=BoundOI(scope, Decimal('25'), received, end+M),
                  rpd=Rpd5(scope, received, 'LONG', 1), as_of_ms=received, valid_until_ms=end+M)
    result = decide(**inputs)
    assert result.state == 'PRIMARY_SIGNAL_ONLY', (
        'C11_LIFECYCLE_KNOWN_POSITIVE_TAPE_DID_NOT_TRIGGER_EXACT_RULE', result.state, result.reason)
    # The production strategy adapter expects scoped checkpoint evidence,
    # not the raw pure decision seam's oi/rpd keyword names.
    inputs['bound_oi'] = inputs.pop('oi')
    inputs.pop('rpd')
    inputs.update(rpd_segment=None,completed_bars5=(),
                  rpd_checkpoint=ClosedRpdState(scope,received,True,True,1.))
    return inputs, price
