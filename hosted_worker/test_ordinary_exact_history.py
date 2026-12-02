"""Historical continuation fixture: partial canonical, partial busy, no real request."""
from pathlib import Path
from types import SimpleNamespace as N
import sys
root=Path(__file__).parent/'source'
sys.path[:0]=[str(root/'c11_owned_modules'),str(root/'c11_worker'),
              str(root/'c11_worker'/'ports'),str(root.parent.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,FIVE as F,MINUTE as M,QUARTER as Q,SegmentStart
from native_minute_admission_loop import MinuteAdmissionLoop
from rpd_checkpoint import RpdState

E=Q*800
now=E+3_000
symbol='SYNTHUSDT'
fact=N(symbol=symbol,pair='SYNTH/USDT:USDT',origin=E-270*Q,boundary=E,generation=10)
previous=E-4*Q
a,b,c=previous+2*M,previous+3*M,previous+8*M
holes={a,b,c}
held=[(c,c+M)]
db=CausalBars(':memory:')
segment=SegmentStart(symbol,fact.origin,fact.origin)
db.set_segment(segment)
rpd=RpdState.start(segment)
def shaped(opened,width):
    return ClosedBar(opened,opened+width,100.,101.,99.,100.,10.*(width//M),1000.*(width//M))
for t in range(fact.origin,previous,F):
    rpd.advance(shaped(t,F),t+F)
with db.db:
    db.db.execute('INSERT INTO rpd_checkpoint VALUES (?,?)',(symbol,rpd.pack()))
floor=E-260*Q
db.record(symbol,M,tuple(shaped(t,M) for t in range(floor,E-Q,M) if t not in holes))
db.record(symbol,Q,tuple(shaped(t,Q) for t in range(floor,E-Q,Q) if t!=previous))
db.record(symbol,F,tuple(shaped(t,F) for t in range(previous+Q,E-Q,F)))
owner=N(store=db,run=N(wall=lambda:now,closed=False,queue=N(inflight={})),
        check_store=lambda:None,tap=N(current=lambda x:x is fact),worker=N(freqtrade=N()))
loop=MinuteAdmissionLoop(owner,lambda _:None)
loop.phase=lambda:True
loop.blank_bootstrap=lambda _:False
jobs=[]
loop.pending=N(drain=lambda _:None,inflight_ranges=lambda _:(),offer=lambda j,f:(jobs.append((j,f)) or True))
try:
    loop.tick((fact,),occupied_ranges=lambda _:held)
    attempted=tuple(t for j,_ in jobs for t in range(j.start,j.stop,M))
    assert attempted==(a,b), ('C11_ORDINARY_OVERFETCH_EXPECTED_TWO',len(attempted))
    j,f=jobs.pop()
    assert j.exact_fragment and not j.bootstrap and j.child()['bootstrap']
    body=[[t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0'] for t in attempted]
    loop.complete(j,f,(now-2,now-1,body))
    loop.tick((fact,),occupied_ranges=lambda _:held)
    assert not jobs and not db.range(symbol,Q,previous,previous+Q,now)
    assert db.range(symbol,M,a,b+M,now) and not db.range(symbol,M,c,c+M,now)
    held.clear()
    db.record(symbol,M,(shaped(c,M),))
    loop.tick((fact,),occupied_ranges=lambda _:held)
    assert not jobs and db.range(symbol,Q,previous,previous+Q,now)
    original=RpdState.restore(db.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',(symbol,)).fetchone()[0])
    assert original.origin==fact.origin and original.next_open==E-Q, 'C11_ORDINARY_CHECKPOINT_DID_NOT_ADVANCE'
    after=db.db.total_changes
    loop.tick((fact,),occupied_ranges=lambda _:held)
    assert not jobs and db.db.total_changes==after
    print('C11_ORDINARY_EXACT_HOLES_REPAIRED_CANONICAL_AND_CHECKPOINT_ONCE')
finally:
    loop.archive_fallback.close()
