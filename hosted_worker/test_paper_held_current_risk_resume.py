"""Synthetic packaged native-state regression; no venue or retained trade data."""
import sqlite3
from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace as NS
from causal_bars import MINUTE as M
from causal_exit_basis import CausalExitBasis, Holding, live_choice
import paper_held_current_risk_resume as f
import release_stage

past=21*M
active=30*M
base=Holding.start(10*M,100.,94.)
guard=replace(base.atr.guard,loss=replace(base.atr.guard.loss,author_armed=True))
proved=replace(base,old=replace(base.old,last_E=20*M),
    atr=replace(base.atr,guard=guard,last_E=20*M,published=104.,peak=108.))
old=replace(proved,old=replace(proved.old,last_E=15*M),
    atr=replace(proved.atr,last_E=15*M,published=101.))
binding='a'*64
original=old.pack()
def request(**kw):
    return dict(dict(schema='C11_REVIEWED_HELD_RESUME_V1',trade_id=7,binding=binding,
        incumbent_hash=sha256(original.encode()).hexdigest(),
        missed_close=past,missed_low=103.,proved_state=proved.pack(),
        not_before=active,expires_ms=active+M),**kw)

def fixture():
    db=sqlite3.connect(':memory:')
    db.execute('CREATE TABLE c11_holding (trade_id INTEGER PRIMARY KEY,binding TEXT,payload TEXT)')
    db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(7,binding,original))
    db.commit()
    current=NS(received_ms=active+1,low=105.,op=106.,valid=lambda _:True)
    previous=NS(received_ms=past+1,low=103.,op=106.,valid=lambda _:True)
    class Store:
        def range(self,s,w,l,r,n):
            return (current,) if r==active else (previous,)
    store=Store()
    store.db=db
    bot=NS(config={'dry_run':True},native_paper_exchange=lambda:True,policy=NS(bars=store))
    t=NS(id=7,is_open=True,is_short=False,has_open_orders=False,open_rate=100.,initial_stop_loss=94.)
    return db,bot,t,current,previous

def invoke(doc=None,mutate=lambda *a:None,clock=active+2,expected=None):
    db,bot,t,current,previous=fixture()
    mutate(db,bot,t,current,previous)
    v=f.ReviewedHeldResume(request() if doc is None else doc)
    value=v.apply(bot,t,'EXAMPLE',binding,original,active,clock)
    if expected:
        assert value is not None and value.floor()==104 and value.old.last_E==active
        assert db.execute('SELECT count(*) FROM c11_paper_risk_resume_audit').fetchone()==(1,)
        assert v.apply(bot,t,'EXAMPLE',binding,value.pack(),active,clock) is None
    else:
        assert value is None
        assert db.execute("SELECT count(*) FROM sqlite_master WHERE name='c11_paper_risk_resume_audit'").fetchone()==(0,)

invoke(expected=True)
invoke(clock=active-1)
invoke(clock=active+M)
invoke(request(binding='b'*64))
invoke(request(incumbent_hash='b'*64))
invoke(request(trade_id=8))
invoke(mutate=lambda db,b,t,c,p:setattr(t,'has_open_orders',True))
invoke(mutate=lambda db,b,t,c,p:b.config.update(dry_run=False))
invoke(mutate=lambda db,b,t,c,p:setattr(c,'received_ms',active-1))
invoke(mutate=lambda db,b,t,c,p:setattr(p,'low',105))
db,bot,t,*_=fixture()
db.execute('UPDATE c11_holding SET payload=?',('different',))
db.commit()
try:
    f.ReviewedHeldResume(request()).apply(bot,t,'EXAMPLE',binding,original,active,active+2)
except ValueError as err:
    assert str(err)=='C11_REVIEWED_HELD_RESUME_CHECKPOINT_CHANGED'
else:
    raise AssertionError('changed native checkpoint accepted')
assert db.execute('SELECT count(*) FROM c11_paper_risk_resume_audit').fetchone()==(0,)
assert not release_stage._paper_envelope_shape(dict(schema='C11_DOCKER_PAPER_ENVELOPE_V3',
    destination_profile={}, paper_record={}, history_quarantine=[]),detached=True)
envelope=dict(schema='C11_DOCKER_PAPER_ENVELOPE_V3',destination_profile={},
    paper_record={},history_quarantine=[],held_resume=request())
assert release_stage._paper_envelope_shape(envelope,detached=True)
assert not release_stage._paper_envelope_shape(envelope,detached=False)
db,bot,t,*_=fixture()
v=f.ReviewedHeldResume(request())
state=v.apply(bot,t,'EXAMPLE',binding,original,active,active+2)
basis=CausalExitBasis(t.id,'EXAMPLE/USDT:USDT',state.old.entry_E,active,state,None,())
assert live_choice(basis,106.,106.) is None
assert live_choice(basis,106.,104.)[0]=='ORIGINAL_ARMED_TRAIL_INTRABAR'
assert live_choice(basis,104.,103.)[0]=='ORIGINAL_ARMED_TRAIL_GAP'
assert db.execute('SELECT COUNT(*) FROM c11_paper_risk_resume_audit').fetchone()==(1,)
print('C11_PAPER_CURRENT_RISK_RESUME_NATIVE_STATE_AUDITED_ONCE')

# Connect the synthetic custody data through the live-only subclass. Separate
# direct assertions above test refusals and atomicity; this catches missing
# wiring despite a green pure helper.
from unittest.mock import patch
from paper_holding_continuity import PaperHoldingContinuity
from causal_exit_basis import NativeHoldingEvidence

db,bot,t,*_=fixture()
bot.policy.reviewed_held_resume=f.ReviewedHeldResume(request())
t.pair='EXAMPLE/USDT:USDT'
reader=PaperHoldingContinuity(lambda *a,**k:None)

def checked_native_read(self,bot,trade,clock):
    self._refill_expired_leading_context(bot,'EXAMPLE',old,active+2,False)
    raise AssertionError('trusted recovery did not return a native holding basis')

with patch.object(NativeHoldingEvidence,'read',checked_native_read), \
     patch('paper_holding_continuity.wall_ms',return_value=active+2), \
     patch('paper_holding_continuity.contour_context',return_value=(105.,())):
    result=reader.read(bot,t,active)
assert isinstance(result,CausalExitBasis) and result.active==active
assert result.fresh_trail_touch is None
assert result.state.floor()==104. and not result.state.queue()
assert reader._resume_context is None
print('C11_PAPER_CURRENT_RISK_RESUME_WIRED_TO_NATIVE_HOLDING')

# A separate outage incident never applies ReviewedHeldResume or writes a ledger.
from paper_incident_validation import native_contract, IncidentRefused
import json
incident_checkpoint=json.dumps({'last_observed_close':old.old.last_E,'positions':[{'payload':old.pack()},{'payload':old.pack()}]},sort_keys=True).encode()
native_contract(incident_checkpoint,sha256(incident_checkpoint).hexdigest())
try:
    native_contract(incident_checkpoint,'0'*64)
except IncidentRefused:
    pass
else:
    raise AssertionError('unbound incident checkpoint accepted')
print('C11_INCIDENT_NATIVE_HOLDING_VALIDATION_NO_ACTIVATION')

# Actual packaged Holding roundtrip for an unarmed and an armed synthetic
# outage position. Test time is a synthetic fixture only; the public entry
# remains real wall-clock and neither proposal is applied to a database.
from paper_incident_validation import plan_current_incident
from unittest.mock import patch
enc=lambda d:json.dumps(d,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
h=lambda b:sha256(b).hexdigest()
last=15*M
unarmed=replace(base,old=replace(base.old,last_E=last),atr=replace(base.atr,last_E=last))
checkpoint=dict(schema='c11-paper-incident-checkpoint-v1',account_id='a'*64,ledger_sha='b'*64,
    checkpoint_sha='c'*64,initial_balance=1000,mode='dry_run',first_missing_close=last+M,last_observed_close=last,
    positions=[],open_orders=[],pending_intents=[],unknown_intents=[])
observation={k:v for k,v in checkpoint.items() if k not in ('mode','initial_balance','positions')}
observation.update(schema='c11-paper-incident-observation-v1',recovery_close=active,observed_ms=active+5,positions=[])
for i,holding in enumerate((unarmed,old)):
    payload=holding.pack();identity=dict(trade_id=i+1,symbol='SYNTHETIC'+str(i),binding=str(i+1)*64,account_row_sha=str(i+3)*64)
    checkpoint['positions'].append(dict(identity,payload=payload))
    feature=dict(loss_atr15=1.,guard_atr5=1.,guard_multiplier=2.,signed_er=.2,previous_signed_er=.1,source_at15=active,source_at5=active,source_at_er=active)
    observation['positions'].append(dict(identity,payload_sha=h(payload.encode()),received_ms=active+1,bar_open_ms=active-M,bar_close_ms=active,price=110.,feature_sha=h(enc(feature)),feature_observed_ms=active+3,features=feature))
cb,ob=enc(checkpoint),enc(observation)
with patch('paper_incident_validation.time.time_ns',return_value=(active+10)*1000000):
    candidate=plan_current_incident(cb,ob,checkpoint_sha=h(cb),observed_sha=h(ob))
assert candidate['native_restore_proved'] and candidate['native_proposal_roundtrip'] and not candidate['activation_authorized']
assert candidate['requires_current_venue'] and len(candidate['proposed_states'])==2 and not candidate['ledger_writes']
for before,item in zip((unarmed,old),candidate['proposed_states']):
    actual=Holding.restore(item['proposed_payload'])
    assert actual==replace(before,old=replace(before.old,last_E=active),atr=replace(before.atr,last_E=active))
    assert actual.floor()==before.floor() and actual.atr.guard==before.atr.guard
print('C11_INCIDENT_TWO_NATIVE_CLOCK_BRIDGE_PROPOSALS_NO_ACTIVATION')
