"""Check computed historical wire ranges; no live endpoint or strategy signal."""
from pathlib import Path
from random import Random
import sys
from types import SimpleNamespace as N, ModuleType

source=Path(__file__).parent/'source'
sys.path[:0]=[str(source/'c11_owned_modules'),str(source/'c11_worker'),
              str(source/'c11_worker'/'ports'),str(source/'c11_background_review'),str(source.parent.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q
from native_primary_lane import NativePrimaryLane
from primary_only_route import PAGE,SweepMinuteJob,sweep_missing_minute_ranges
try:
    import stage_pin
except ModuleNotFoundError:
    # The build generates this launch-only pin. The decoded page
    # schema never consults it; packaged CI imports the genuine module.
    sys.modules['stage_pin']=ModuleType('stage_pin')
from shared_history_child import decode_page

E=Q*800
now=E+2_000
start=Q*100
stop=start+3*PAGE
db=CausalBars(':memory:')
proof=N(open_ms=Q*10)
db.contract_segment=lambda symbol,listing,clock:proof
owner=N(worker=N(freqtrade=N(config={'dry_run':True})),store=db,
        run=N(wall=lambda:now,closed=False,queue=N(inflight={},protection_due=lambda:False)),
        minute_admission=N(cycle_headroom=lambda:True),tap=N(current=lambda fact:True))
lane=NativePrimaryLane(owner,lambda _:None)
universe=tuple(range(start,stop,M))
symbols=('EMPTYUSDT','PARTIALUSDT','SCATTERUSDT','LONGUSDT')
rng=Random(951)
def timestamps(symbol):
    if symbol==symbols[0]: return set()
    if symbol==symbols[1]: return {start+i*M for i in range(495-7,495+19)}
    if symbol==symbols[2]: return set(rng.sample(universe,73))
    return set(universe)
def row(t):
    return [t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0']

for symbol in symbols:
    missing=timestamps(symbol)
    known=set(universe)-missing
    busy=() if symbol in (symbols[0],symbols[3]) else ((min(missing),min(missing)+2*M),)
    want=[t for t in sorted(missing) if not any(a<=t<b for a,b in busy)]
    db.record(symbol,M,tuple(ClosedBar(t,t+M,100.,101.,99.,100.,10.,1000.) for t in sorted(known)))
    facts=N(symbol=symbol,generation=11,boundary=E,origin=Q)
    got=[]
    counts=[]
    # Each existing PAGE bound is the per-HTTP transport envelope. This
    # intentionally tests >PAGE total; windows represent subsequent slices.
    for left in range(start,stop,PAGE):
        right=left+PAGE
        witness=N(fact=facts,proof=proof,deficit=(left,right))
        for a,b in sweep_missing_minute_ranges(left,right,known,busy):
            j=SweepMinuteJob(symbol,11,E,Q,proof.open_ms,left,a,b,'a'*32,gap_stop=right)
            wire=decode_page(j.child())
            attempted=list(range(wire['startTime'],wire['endTime']+1,M))
            assert wire['symbol']==symbol and wire['limit']==len(attempted), 'C11_SWEEP_WIRE_WIDTH_NOT_COMPUTED'
            counts.append(wire['limit'])
            got.extend(attempted)
            lane.complete_sweep_history(j,witness,(now-1,now,[row(t) for t in attempted]))
    assert got==want, ('C11_SWEEP_ARBITRARY_TICKS_INCOMPLETE',len(want),len(got))
    stored={r[0] for r in db.db.execute('SELECT open_ms FROM candle WHERE symbol=? AND width=?',(symbol,M))}
    assert stored==known|set(want), ('C11_SWEEP_SQLITE_MISSING_OR_OVERWRITTEN',len(known)+len(want),len(stored))
    assert not lane._typed_evidence, 'C11_SWEEP_GRANTED_STRATEGY_AUTHORITY'
    if symbol==symbols[-1]:
        assert len(counts)==3 and sum(counts)==len(universe), 'C11_SWEEP_WRONG_LONG_TOTAL'
    print('C11_SWEEP_EXACT_HISTORY_PASS',symbol,len(want),len(counts))
