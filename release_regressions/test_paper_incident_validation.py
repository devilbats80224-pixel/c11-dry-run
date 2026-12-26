"""Synthetic offline contract. No live account data, venue, or writes."""
import copy
import json
import pathlib
import sys
import unittest
from hashlib import sha256

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'hosted_worker/source/c11_worker'))
from paper_incident_validation import _validate,IncidentRefused,MINUTE

def encode(d):return json.dumps(d,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def h(b):return sha256(b).hexdigest()
def fixture():
    last=20*MINUTE;close=30*MINUTE;now=close+1000
    base=dict(schema='c11-paper-incident-checkpoint-v1',account_id='a'*64,ledger_sha='b'*64,checkpoint_sha='c'*64,
        initial_balance=1000,mode='dry_run',first_missing_close=last+MINUTE,last_observed_close=last,
        positions=[],open_orders=[],pending_intents=[],unknown_intents=[])
    obs={k:v for k,v in base.items() if k not in ('mode','initial_balance','positions')}
    obs.update(schema='c11-paper-incident-observation-v1',recovery_close=close,observed_ms=close+500,positions=[])
    for i in range(2):
        payload=encode(dict(schema='c11-causal-holding-v1',old=dict(entry=100.,hard_stop=94.,entry_E=10*MINUTE,last_E=last,held=True,pending=False,passed_stage=101.),
            atr=dict(entry=100.,last_E=last,pending=False,published=104.,peak=108.,guard=dict(loss=dict(author_armed=True))),
            mature=dict(line=105.,queued=False,lowerhigh=False),blocked=None,weak_pending=False,early2_pending=False)).decode()
        pos=dict(trade_id=i+1,symbol=f'SYNTHETIC{i}',binding=str(i+1)*64,payload=payload,account_row_sha=str(i+3)*64)
        base['positions'].append(pos)
        features=dict(loss_atr15=1.,guard_atr5=1.,guard_multiplier=2.,signed_er=.2,previous_signed_er=.1,source_at15=close,source_at5=close,source_at_er=close)
        obs['positions'].append(dict(trade_id=i+1,symbol=pos['symbol'],binding=pos['binding'],payload_sha=h(payload.encode()),account_row_sha=pos['account_row_sha'],
            received_ms=close+100,bar_open_ms=close-MINUTE,bar_close_ms=close,price=106. if i==0 else 93.,feature_sha=h(encode(features)),
            feature_observed_ms=close+200,features=features))
    return base,obs,now

def run(b,o,now):
    bb,oo=encode(b),encode(o)
    return _validate(bb,oo,checkpoint_sha=h(bb),observed_sha=h(oo),now_ms=now,synthetic=True)

class TestIncident(unittest.TestCase):
    def test_exact_two_current_risk_observations_no_authority(self):
        b,o,now=fixture();before=copy.deepcopy((b,o));r=run(b,o,now)
        self.assertEqual((b,o),before);self.assertEqual(r['status'],'synthetic-contract-only')
        self.assertEqual(r['gap']['unobserved_minutes'],9);self.assertFalse(r['activation_authorized'])
        self.assertEqual([x['risk_observation'] for x in r['positions']],['above-retained-thresholds','hard-stop-at-or-below'])
        self.assertEqual((r['historical_decisions_created'],r['fills_created'],r['ledger_writes']),(0,0,0))
    def test_refuses_drift_and_missing_current_evidence(self):
        cases=[
            lambda b,o:b.update(initial_balance=999),lambda b,o:b.update(mode='live'),lambda b,o:o.update(ledger_sha='d'*64),
            lambda b,o:o['positions'].pop(),lambda b,o:o['positions'].reverse(),lambda b,o:o.update(open_orders=[1]),
            lambda b,o:b.update(unknown_intents=[1]),lambda b,o:o.update(first_missing_close=1),
            lambda b,o:o.update(observed_ms=o['recovery_close']-1),lambda b,o:o['positions'][0].update(received_ms=1),
            lambda b,o:o['positions'][0].update(feature_observed_ms=1),lambda b,o:o['positions'][0].update(feature_sha='f'*64),
            lambda b,o:o['positions'][0].update(payload_sha='f'*64),lambda b,o:o['positions'][0].update(account_row_sha='f'*64),
            lambda b,o:o['positions'][0].update(price=-1),lambda b,o:o['positions'][0].update(bar_close_ms=1)]
        for i,change in enumerate(cases):
            with self.subTest(i=i):
                b,o,now=fixture();change(b,o)
                with self.assertRaises(IncidentRefused):run(b,o,now)
        b,o,now=fixture()
        with self.assertRaises(IncidentRefused):run(b,o,now+MINUTE)
    def test_independent_pending_intents_are_mandatory_on_both_sides(self):
        for side in (0,1):
            for change in (lambda d:d.pop('pending_intents'),lambda d:d.update(pending_intents=[1]),lambda d:d.update(pending_intents=None)):
                b,o,now=fixture();change((b,o)[side])
                with self.assertRaises(IncidentRefused):run(b,o,now)

    def test_negative_mature_line_cannot_pass_even_with_matching_payload_pin(self):
        b,o,now=fixture();p=b['positions'][0];m=o['positions'][0]
        payload=json.loads(p['payload']);payload['mature']['line']=-1
        p['payload']=encode(payload).decode();m['payload_sha']=h(p['payload'].encode())
        with self.assertRaisesRegex(IncidentRefused,'RISK_STATE'):run(b,o,now)

    def test_wrong_independent_pin_denied(self):
        b,o,now=fixture();bb,oo=encode(b),encode(o)
        with self.assertRaisesRegex(IncidentRefused,'EVIDENCE_PIN'):
            _validate(bb,oo,checkpoint_sha='0'*64,observed_sha=h(oo),now_ms=now,synthetic=True)


    def test_outage_continuation_plan_preserves_risk_and_marks_gap(self):
        from paper_incident_validation import _continuation_plan
        b,o,now=fixture();o['positions'][1]['price']=106.
        before=copy.deepcopy((b,o));bb,oo=encode(b),encode(o)
        r=_continuation_plan(bb,oo,checkpoint_sha=h(bb),observed_sha=h(oo),now_ms=now,synthetic=True)
        self.assertEqual((b,o),before)
        self.assertEqual(r['status'],'isolated-continuation-plan-only')
        self.assertFalse(r['activation_authorized']);self.assertFalse(r['native_restore_proved'])
        self.assertEqual(r['gap'],{'first_missing_close':b['first_missing_close'],'end_exclusive':o['recovery_close'],'unobserved_minutes':9})
        self.assertEqual(len(r['proposed_states']),2)
        for base,proposal in zip(b['positions'],r['proposed_states']):
            old=json.loads(base['payload']);new=json.loads(proposal['proposed_payload'])
            self.assertEqual(proposal['incumbent_hash'],h(base['payload'].encode()))
            self.assertEqual(new['old'].pop('last_E'),o['recovery_close']);self.assertEqual(new['atr'].pop('last_E'),o['recovery_close'])
            old['old'].pop('last_E');old['atr'].pop('last_E');self.assertEqual(new,old)
        self.assertEqual((r['historical_decisions_created'],r['fills_created'],r['ledger_writes']),(0,0,0))

    def test_outage_continuation_plan_no_rebase_if_any_current_stop(self):
        from paper_incident_validation import _continuation_plan
        b,o,now=fixture();bb,oo=encode(b),encode(o)
        r=_continuation_plan(bb,oo,checkpoint_sha=h(bb),observed_sha=h(oo),now_ms=now,synthetic=True)
        self.assertEqual(r['status'],'current-risk-close-review-required')
        self.assertEqual(r['proposed_states'],[]);self.assertFalse(r['activation_authorized'])
        with self.assertRaisesRegex(IncidentRefused,'OUTAGE_OR_CURRENT_CLOCK'):
            _continuation_plan(bb,oo,checkpoint_sha=h(bb),observed_sha=h(oo),now_ms=now+MINUTE,synthetic=True)


    def test_atomic_dual_proposal_rolls_back_on_second_incumbent_or_audit_drift(self):
        import sqlite3
        from paper_incident_validation import _commit_dual_outage_proposal
        b,o,now=fixture();o['positions'][1]['price']=106.;bb,oo=encode(b),encode(o)
        from paper_incident_validation import _continuation_plan
        plan=_continuation_plan(bb,oo,checkpoint_sha=h(bb),observed_sha=h(oo),now_ms=now,synthetic=True)
        # This is an in-memory transaction unit test, not a signed grant or
        # venue authorization. The runtime caller must provide these checks.
        plan['native_restore_proved']=plan['native_proposal_roundtrip']=True
        for drift in (False,True):
            db=sqlite3.connect(':memory:');db.execute('CREATE TABLE c11_holding(trade_id INTEGER PRIMARY KEY,binding TEXT,payload TEXT)')
            for p in b['positions']:db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(p['trade_id'],p['binding'],p['payload'] if not(drift and p['trade_id']==2) else 'changed'))
            db.commit();before=db.execute('SELECT * FROM c11_holding ORDER BY trade_id').fetchall(); checks=[]
            def verify():checks.append(1)
            if drift:
                with self.assertRaises(IncidentRefused):_commit_dual_outage_proposal(db,plan,verify_context=verify,now=lambda:now)
                self.assertEqual(db.execute('SELECT * FROM c11_holding ORDER BY trade_id').fetchall(),before)
                self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='c11_paper_outage_resume_audit'").fetchone())
            else:
                _commit_dual_outage_proposal(db,plan,verify_context=verify,now=lambda:now)
                self.assertEqual(len(checks),2)
                self.assertEqual(db.execute('SELECT COUNT(*) FROM c11_paper_outage_resume_audit').fetchone(),(2,))
                self.assertEqual([x[0] for x in db.execute('SELECT payload FROM c11_holding ORDER BY trade_id')],[x['proposed_payload'] for x in plan['proposed_states']])
                after=db.execute('SELECT * FROM c11_holding ORDER BY trade_id').fetchall()
                with self.assertRaises(IncidentRefused):_commit_dual_outage_proposal(db,plan,verify_context=verify,now=lambda:now)
                self.assertEqual(db.execute('SELECT * FROM c11_holding ORDER BY trade_id').fetchall(),after)
            db.close()


    def test_atomic_dual_commit_never_survives_lost_context_or_clock(self):
        import sqlite3
        from paper_incident_validation import _commit_dual_outage_proposal,_continuation_plan
        for stale in (False,True):
            b,o,now=fixture();o['positions'][1]['price']=106.;bb,oo=encode(b),encode(o)
            plan=_continuation_plan(bb,oo,checkpoint_sha=h(bb),observed_sha=h(oo),now_ms=now,synthetic=True)
            plan['native_restore_proved']=plan['native_proposal_roundtrip']=True
            db=sqlite3.connect(':memory:');db.execute('CREATE TABLE c11_holding(trade_id INTEGER PRIMARY KEY,binding TEXT,payload TEXT)')
            for x in b['positions']:db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(x['trade_id'],x['binding'],x['payload']))
            db.commit();before=db.execute('SELECT * FROM c11_holding ORDER BY trade_id').fetchall();checks=[]
            def verify():
                checks.append(1)
                if len(checks)==2 and not stale:raise IncidentRefused('SYNTHETIC_WRITER_LOST')
            with self.assertRaisesRegex(IncidentRefused,'OUTAGE_OR_CURRENT_CLOCK' if stale else 'SYNTHETIC_WRITER_LOST'):
                _commit_dual_outage_proposal(db,plan,verify_context=verify,now=lambda:now+MINUTE if stale and len(checks)==2 else now)
            self.assertEqual(db.execute('SELECT * FROM c11_holding ORDER BY trade_id').fetchall(),before)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='c11_paper_outage_resume_audit'").fetchone());db.close()

if __name__=='__main__': unittest.main()
