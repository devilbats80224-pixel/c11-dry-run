"""Native foreground history must request only timestamp gaps, not full affected quarters."""
from pathlib import Path
import sys
from types import SimpleNamespace as N
source=Path(__file__).parent/'source'
sys.path[:0]=[str(source/'c11_owned_modules'),str(source/'c11_worker'),
              str(source/'c11_worker'/'ports'),str(source.parent.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q
from native_primary_lane import NativePrimaryLane
from rpd_checkpoint import WARM

E=Q*800
floor=((E-WARM*5*M)//Q)*Q
now=E+2_000
sym='SYNTHUSDT'
scope=N(symbol=sym,pair='SYNTH/USDT:USDT',generation=11,end=E,expires=E+60_000)
fact=N(symbol=sym,pair=scope.pair,generation=11,boundary=E,origin=Q)
db=CausalBars(':memory:')
owner=N(worker=N(freqtrade=N(config={'dry_run':True})),store=db,pending=None,check_store=lambda:None,
        run=N(wall=lambda:now,closed=False,queue=N(inflight={},protection_due=lambda:False),
              plan=N(provisional_scope=lambda pair,end:scope,current=lambda s,t:s is scope,last={})),
        minute_admission=N(cycle_headroom=lambda:True),tap=N(current=lambda f:f is fact))
lane=NativePrimaryLane(owner,lambda _:None)
lane.marker=E
lane.recorded[sym]='REQUIRES_ORIGINAL_RPD'
holes=(E-6*Q+2*M,E-6*Q+3*M,E-5*Q+12*M)
db.record(sym,M,tuple(ClosedBar(t,t+M,11.,12.,10.,11.,10.,110.) for t in range(floor,E,M) if t not in holes))
jobs=[]
lane.pending=N(drain=lambda _:None,inflight_ranges=lambda _:(),offer=lambda j,w:(jobs.append((j,w)) or True))
lane.tick((fact,),lambda:True)
attempted=tuple(t for j,_ in jobs for t in range(j.start,j.stop,M))
assert attempted==holes, ('C11_FOREGROUND_REFETCHED_ALREADY_STORED_MINUTES',len(holes),len(attempted))
assert [j.n for j,_ in jobs]==[2,1] and all(j.exact_partial and j.child()['bootstrap'] for j,_ in jobs)
existing_inputs=db.db.execute('SELECT * FROM candle ORDER BY open_ms').fetchall()
for j,witness in jobs:
    rows=[[t,'11','12','10','11','10',t+M-1,'110',1,'0','0','0'] for t in range(j.start,j.stop,M)]
    lane.complete(j,witness,(now-2,now-1,rows))
assert len(db.range(sym,M,floor,E,now))==(E-floor)//M, 'C11_FOREGROUND_MISSING_MINUTES_NOT_PERSISTED'
assert db.db.execute('SELECT * FROM candle WHERE width=? AND open_ms NOT IN (?,?,?) ORDER BY open_ms',
                     (M,*holes)).fetchall()==existing_inputs, 'C11_FOREGROUND_EXISTING_MINUTES_CHANGED'
for ft in {t//(5*M)*5*M for t in holes}:
    bar,=db.range(sym,5*M,ft,ft+5*M,now)
    assert (bar.op,bar.high,bar.low,bar.close,bar.volume,bar.quote)==(11.,12.,10.,11.,50.,550.), 'C11_RPD_PARTIAL_FIVE_NOT_REBUILT'
jobs.clear()
lane.tick((fact,),lambda:True)
assert not jobs and not lane._typed_evidence, 'C11_FOREGROUND_REFETCH_OR_SYNTHETIC_AUTHORITY'
print('C11_FOREGROUND_REQUESTED_ONLY_ACTUAL_HOLES_AND_REBUILT_CLOSED_5M')
