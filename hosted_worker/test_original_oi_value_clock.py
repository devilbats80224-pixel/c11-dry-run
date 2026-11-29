"""Pin the original backtest OI clock independent of an active feed lease."""
from decimal import Decimal
from closed_oi_value import ClosedOiValue, DAY, FIVE, OiFact

symbol='LYNUSDT'
# Preserved public OI magnitudes from the verified historical LYN NW5
# decision tape. A fixture receipt before E is not proof of live availability.
E=1793578200000
p=E-FIVE
anchor=p-DAY
initial=[
    OiFact(symbol,p,p+10,'11400154.9832400000000000'),
    OiFact(symbol,anchor,anchor+10,'8174948.7552000000000000'),
    # Challenge exact-grid alignment: latest is not the original E−5m input.
    OiFact(symbol,E,E,'1'),
]
x=ClosedOiValue(symbol,E,initial)
assert x.ratio(E).quantize(Decimal('.000001'))==Decimal('.394523'), (
    f'C11_ARCHIVED_LYN_OI expected=0.394523 actual={x.ratio(E)}')
assert x.episode(E) is None, 'C11_NO_PRIOR_NEGATIVE_MUST_NOT_INVENT_ONSET'
assert ClosedOiValue(symbol,E,[*initial[1:],OiFact(symbol,p,E+1,initial[0].value)]).ratio(E) is None, (
    'C11_FUTURE_RECEIPT_MUST_NOT_BECOME_PAST_OI')
assert ClosedOiValue(symbol,E,[*initial,OiFact(symbol,p,E, '100')]).ratio(E) is None, (
    'C11_CONFLICTING_EXACT_OI_MUST_REMAIN_UNKNOWN')

# Same length and coverage as the live 5m path would calculate: rates
# use a strict previous-negative boundary and consume exact 5m clocks.
start=E-FIVE*3
tape=[]
for j, val in enumerate(('119.99999999999999','120','150','121','130')):
    stamp=start+(j-1)*FIVE
    tape.extend((OiFact(symbol,stamp-DAY,stamp-DAY,'100'),OiFact(symbol,stamp,stamp,val)))
recent=ClosedOiValue(symbol,E,tape)
assert recent.ratio(start)==Decimal('.1999999999999999'), 'C11_OI_DECIMAL_BELOW_THRESHOLD'
assert recent.ratio(start+FIVE)==Decimal('.20'), 'C11_OI_DECIMAL_THRESHOLD_INCLUSIVE'
assert recent.episode(E)==start+FIVE, f'C11_EXACT_IN_BAND_ONSET expected={start+FIVE} actual={recent.episode(E)}'
gap=[v for v in tape if v.period_end!=start+FIVE]
assert ClosedOiValue(symbol,E,gap).episode(E) is None, 'C11_OI_GAP_MUST_NOT_INVENT_ONSET'
print('C11_ORIGINAL_OI_VALUE_CLOCK_PASS')
