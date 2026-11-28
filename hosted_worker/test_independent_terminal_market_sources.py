"""An independent backup quarter may differ without becoming a strategy veto."""
import sys
from decimal import Decimal
sys.path[:0]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports"]
from causal_bars import CausalBars,ClosedBar,MINUTE,QUARTER
from c11_nw15_primary_signal_port_v1.primary15 import Candle15,WARM,classify
from closed_minute_basis import project_closed_minutes
from c11_primary_decision_seam_v1.primary_seam import BoundOI,MinuteInput,Rpd5,Scope,decide
from c11_closed5_rejected_break_port_v1.rejected_break import ClosedMinute

E=1795880700000
seen=E+500
symbol='SOURCEUSDT'


def bar(opened, width, price):
    return ClosedBar(opened,opened+width,price,price+1,price-1,price,2,price*2)


def run(count, keep_direct=True):
    store=CausalBars(':memory:')
    try:
        raw=tuple(bar(E-(WARM-i)*QUARTER,QUARTER,100+i/20+(i%7)*.04) for i in range(WARM))
        store.record(symbol,QUARTER,raw if keep_direct else raw[:-1])
        if count:
            minutes=tuple(bar(t,MINUTE,115+(t-E)/MINUTE*.1)
                          for t in range(E-count*MINUTE,E,MINUTE))
            store.record(symbol,MINUTE,minutes)
        candles,closed,actual=store.recent_primary(symbol,E,seen)
        if not count:
            assert actual is not None and actual.reason=='NO_SAME_E_1M_CLOSE'
            return
        terminal,=project_closed_minutes(store,symbol,QUARTER,E-QUARTER,E,seen) if count==15 else (raw[-1],)
        expected_candles=tuple(Candle15(r.open_ms,r.close,r.received_ms) for r in (*raw[:-1],terminal))
        expected=classify(E,seen,expected_candles,terminal.close)
        assert expected.status in ('NW15_PRIMARY_SIGNAL','NO_SIGNAL')
        assert actual==expected and candles[-1].close==terminal.close, (
            'C11_VALID_INDEPENDENT_MARKET_SOURCE_PRICE_BLOCKED',count,actual.reason
        )
        assert store.range(symbol,QUARTER,E-QUARTER,E,seen)==((raw[-1],) if keep_direct else ())
        # Recheck through the actual strategy decision seam. Original 5m/RPD
        # veto still applies; we never replace actual minute values to match.
        scope=Scope(symbol,E)
        args=dict(as_of_ms=seen,valid_until_ms=E+MINUTE,candle_symbol=symbol,candles15=candles,
                  oi=BoundOI(scope,Decimal('25'),E,E+MINUTE),
                  minutes=tuple(MinuteInput(symbol,r.received_ms,ClosedMinute(
                       r.open_ms+MINUTE,r.high,r.low,r.close)) for r in closed))
        assert decide(scope,rpd=Rpd5(scope,E,'LONG',1),**args).state in ('NO_SIGNAL','VETO','PRIMARY_SIGNAL_ONLY')
        assert decide(scope,rpd=Rpd5(scope,E,'SHORT',1),**args).reason=='RPD5_NOT_LONG_NONNEGATIVE'
        # A caller that claims an exact scoped 1m projection must still obey
        # its own internal provenance match; this is not an independent fallback.
        _,_,sealed=store.recent_primary(symbol,E,seen,scoped_quarters=raw)
        assert sealed.reason=='1M_15M_CLOSE_MISMATCH'
    finally:
        store.db.close()


run(15)
run(15, keep_direct=False)
run(10)
run(0)
print('C11_VERIFIED_MINUTES_PREFERRED_AND_DIRECT_FALLBACK_NOT_A_PRICE_GATE')
