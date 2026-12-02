"""Exercise owner commit of a complete current typed receipt with conflicting raw rows."""
from types import SimpleNamespace
from causal_bars import CausalBars,ClosedBar,MINUTE,FIVE,QUARTER
from warm_release_binding import WarmReleaseBinding
from dataclasses import replace

E=1795824900000
stamp=E+1000
store=CausalBars(':memory:')
sc=SimpleNamespace(adapter=SimpleNamespace(ready=SimpleNamespace(store=store)),wall=lambda:E+7000)
route=WarmReleaseBinding(sc)
route._current=lambda s:True
proof=object()
def flat(width,at,v):
    return ClosedBar(at,stamp,1.,1.,1.,1.,v,v)
fixed=tuple(flat(MINUTE,t,1.) for t in range(E-QUARTER,E,MINUTE))
revised=(*fixed[:-1],replace(fixed[-1],high=1.012,close=1.006,volume=2.,quote=2.))
old_incomplete=fixed[:-2]+fixed[-1:]
wide5=tuple(flat(FIVE,t,5.) for t in range(E-QUARTER,E,FIVE))
wide15=(flat(QUARTER,E-QUARTER,15.),)
revised5=(*wide5[:-1],replace(wide5[-1],high=1.012,close=1.006,volume=6.,quote=6.))
selected15=(replace(wide15[0],high=1.012,close=1.006,volume=16.,quote=16.),)
def exact_minute_wire(rows):
    return tuple((r.open_ms,str(r.op),str(r.high),str(r.low),str(r.close),
                  str(r.volume),r.open_ms+MINUTE-1,str(r.quote),0,'0','0','0') for r in rows)

# An authentic shared-terminal observation has no native scheduler ticket.
# It must receive the same immutable selection treatment, without enlarging
# the candidate scope or silently replacing the existing market rows.
from primary_only_route import PrimaryMinuteJob
from typed_terminal_receipt import received_terminal

typed_sym='TYPEDWIDEUSDT'
typed_scope=SimpleNamespace(symbol=typed_sym,pair='TYPEDWIDE/USDT:USDT',
                            generation=32,end=E,expires=E+60_000)
job=PrimaryMinuteJob(typed_sym,32,E,E+60_000,E-QUARTER,E,'a'*32)
token=SimpleNamespace(ticket=job.ticket)
typed=received_terminal(job,token,dict(status=200,wire_ms=stamp-20,received=stamp,
                       rows=list(map(list,exact_minute_wire(revised)))),stamp-30,
                       sc.wall(),lambda tok:tok is token)
assert typed is not None and typed.matches(job,typed_scope,sc.wall())
store.record(typed_sym,MINUTE,old_incomplete)
store.record(typed_sym,FIVE,wide5)
store.record(typed_sym,QUARTER,wide15)
route.data_scope=typed_scope
route.data_typed_proof=typed
route.sc.typed_warm_terminal=lambda s,now:typed if s is typed_scope else None
tape=((MINUTE,tuple(revised)),(FIVE,revised5),(QUARTER,selected15))
route.prepared=(proof,typed_scope,typed,tape,False)
assert route.frame(proof)==selected15, 'C11_TYPED_COMPLETE_TERMINAL_CONFLICT_BLOCKED_NATIVE_FRAME'
assert store.warm_minute_selection(typed_sym,E,32,typed.source_proof,sc.wall())==tape
assert store.range(typed_sym,FIVE,E-QUARTER,E,sc.wall())==wide5
assert store.range(typed_sym,QUARTER,E-QUARTER,E,sc.wall())==wide15
print('C11_TYPED_TERMINAL_CONFLICT_PRESERVES_BOTH_MARKET_OBSERVATIONS')
