"""The same shared typed receipt cannot cross a false target/lease or fake wire."""
from dataclasses import replace
from types import SimpleNamespace as Obj

from causal_bars import MINUTE, QUARTER
from primary_only_route import PrimaryMinuteJob
from shared_native_budget import SharedNativeBudget
from typed_terminal_receipt import received_terminal

E=1796077800000
G=120
S='OWNERUSDT'
P='OWNER/USDT:USDT'
NOW=E+117
clock=lambda:NOW
job=PrimaryMinuteJob(S,G,E,E+60_000,E-QUARTER,E,'c'*32)
m=SharedNativeBudget(clock)
m.set_scope(G,E)
m.note_authoritative_ip_header(E,915,2400)
t=m.try_reserve_history(job)
assert t is not None,'C11_TYPED_RECEIPT_REAL_HEADROOM_REQUIRED'
raw=[[opened,'2','3','1','2','4',opened+MINUTE-1,'8',10,'0','0','0']
     for opened in range(E-QUARTER,E,MINUTE)]
x=dict(status=200,wire_ms=E+101,received=E+112,rows=raw)
accept=lambda message,at=NOW:received_terminal(job,t,message,E+100,at,m.already_sent)
assert accept(x) is None,'C11_TYPED_RECEIPT_UNISSUED_MUST_NOT_SEAL'
assert m.claim_history_send(t,job)
p=accept(x)
assert p is not None
scope=Obj(pair=P,symbol=S,generation=G,end=E,expires=E+60_000)
assert p.matches(job,scope,NOW)
for prop,val in (('pair','OTHER/USDT:USDT'),('symbol','OTHERUSDT'),('generation',G+1),
                 ('end',E+QUARTER),('expires',E+61_000)):
    assert not p.matches(job,Obj(**(vars(scope)|{prop:val})),NOW), 'C11_TYPED_RECEIPT_WRONG_SCOPE'
assert not p.matches(replace(job,ticket='d'*32),scope,NOW)
assert not p.matches(job,scope,E+60_000)
assert p.matches(job,Obj(**(vars(scope)|{'expires':E+59_000})),NOW)
assert not replace(p,source_proof='0'*64).matches(job,scope,NOW)
assert accept(dict(x,wire_ms=E+99)) is None
assert accept(dict(x,received=E+99)) is None
assert accept(dict(x,status=429)) is None
assert accept(dict(x,rows=raw[:-1])) is None
assert accept(dict(x,rows=raw[1:]+raw[:1])) is None
assert accept(x,E+60_000) is None
assert not m.claim_history_send(t,job)
print('C11_TYPED_TERMINAL_METER_WIRE_AND_SCOPE_WITNESS_CONTROLS_PASS',flush=True)
