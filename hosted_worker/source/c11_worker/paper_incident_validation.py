"""Offline, validation-only paper outage evidence. Never activates or writes.

The two independent input pins must be supplied by the owner evidence custodian.
A matching hash does not authenticate a venue or prove an actual measurement.
No historical decisions are synthesized and no risk checkpoint is advanced.
"""
from hashlib import sha256
import json
import math
import re
import time

MINUTE=60_000
_HEX=re.compile(r'[0-9a-f]{64}')
_COMMON={'schema','account_id','ledger_sha','checkpoint_sha','first_missing_close','last_observed_close','positions','open_orders','pending_intents','unknown_intents'}
_BASE=_COMMON|{'initial_balance','mode'}
_OBS=_COMMON|{'recovery_close','observed_ms'}
_POS={'trade_id','symbol','binding','payload','account_row_sha'}
_MARKET={'trade_id','symbol','binding','payload_sha','account_row_sha','received_ms','bar_open_ms','bar_close_ms','price','feature_sha','feature_observed_ms','features'}
_FEATURE={'loss_atr15','guard_atr5','guard_multiplier','signed_er','previous_signed_er','source_at15','source_at5','source_at_er'}

class IncidentRefused(ValueError):
    pass

def need(ok,code):
    if not ok: raise IncidentRefused(code)

def digest(s):
    return sha256(s).hexdigest()

def hex64(x):
    return type(x) is str and _HEX.fullmatch(x) is not None

def integer(x):
    return type(x) is int and x>0

def num(x):
    return type(x) in (int,float) and math.isfinite(x)

def pairs(items):
    d={}
    for k,v in items:
        need(k not in d,'DUPLICATE_KEY')
        d[k]=v
    return d

def parse(raw,pin):
    need(type(raw) is bytes and len(raw)<=262144 and hex64(pin) and digest(raw)==pin,'EVIDENCE_PIN')
    try:
        d=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:None)
    except (ValueError,TypeError) as e:
        raise IncidentRefused('EVIDENCE_JSON') from e
    need(type(d) is dict,'EVIDENCE_JSON')
    return d

def payload_state(raw,last):
    need(type(raw) is str and 0<len(raw)<8192,'NATIVE_PAYLOAD')
    try:
        p=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:None)
        need(p['schema']=='c11-causal-holding-v1','NATIVE_PAYLOAD')
        old,atr,mature=p['old'],p['atr'],p['mature'];loss=atr['guard']['loss']
        need(old['held'] is True and old['pending'] is False and atr['pending'] is False and
             p['blocked'] is None and p['weak_pending'] is False and p['early2_pending'] is False and
             mature['queued'] is False and mature['lowerhigh'] is False,'HELD_PENDING')
        need(integer(old['entry_E']) and old['entry_E']<=last and old['last_E']==atr['last_E']==last,'HELD_CLOCK')
        hard=old['hard_stop']; entry=old['entry']; published=atr['published']; stage=old['passed_stage']; armed=loss['author_armed']
        need(all(num(v) for v in [hard,entry,published,stage,atr['peak'],mature['line']]) and
             0<hard<entry and entry==atr['entry'] and published>=0 and stage>=0 and mature['line']>=0 and
             type(armed) is bool and atr['peak']>=entry,'RISK_STATE')
        floor=max(hard,stage,published if armed else 0)
        return hard,floor,mature['line']
    except (KeyError,TypeError,ValueError) as e:
        if isinstance(e,IncidentRefused): raise
        raise IncidentRefused('NATIVE_PAYLOAD') from e

def features(m,close,observed):
    f=m['features']
    need(type(f) is dict and set(f)==_FEATURE and hex64(m['feature_sha']) and
         digest(json.dumps(f,sort_keys=True,separators=(',',':'),allow_nan=False).encode())==m['feature_sha'],'FEATURE_PIN')
    need(all(num(f[k]) and f[k]>0 for k in ('loss_atr15','guard_atr5','guard_multiplier')) and
         all(num(f[k]) and -1<=f[k]<=1 for k in ('signed_er','previous_signed_er')),'FEATURE_VALUE')
    need(all(integer(f[k]) and f[k]%MINUTE==0 and f[k]<=close and close-f[k]<limit
             for k,limit in [('source_at15',900000),('source_at5',300000),('source_at_er',900000)]) and
         integer(m['feature_observed_ms']) and close<=m['feature_observed_ms']<=observed,'FEATURE_CLOCK')

def _validate(checkpoint_bytes,observed_bytes,*,checkpoint_sha,observed_sha,now_ms,synthetic):
    b=parse(checkpoint_bytes,checkpoint_sha);o=parse(observed_bytes,observed_sha)
    need(set(b)==_BASE and set(o)==_OBS and b['schema']=='c11-paper-incident-checkpoint-v1' and o['schema']=='c11-paper-incident-observation-v1','SCHEMA')
    need(b['mode']=='dry_run' and type(b['initial_balance']) in (int,float) and b['initial_balance']==1000,'ACCOUNT_MODE')
    for k in ('account_id','ledger_sha','checkpoint_sha'):
        need((hex64(b[k]) or k=='account_id' and type(b[k]) is str and re.fullmatch(r'[0-9a-f]{32}',b[k])) and b[k]==o[k],'ACCOUNT_IDENTITY')
    need(all(type(d[k]) is list and not d[k] for d in (b,o) for k in ('open_orders','pending_intents','unknown_intents')),'PENDING_ORDERS_OR_INTENTS')
    last,first,close,observed=b['last_observed_close'],b['first_missing_close'],o['recovery_close'],o['observed_ms']
    need(all(integer(x) and x%MINUTE==0 for x in (last,first,close)) and
         first==last+MINUTE and close>first and o['last_observed_close']==last and o['first_missing_close']==first and
         integer(observed) and close<=observed<=now_ms<close+MINUTE,'OUTAGE_OR_CURRENT_CLOCK')
    need(type(b['positions']) is list and type(o['positions']) is list and len(b['positions'])==len(o['positions'])==2,'POSITION_COUNT')
    receipts=[];ids=set();symbols=set()
    for p,m in zip(b['positions'],o['positions']):
        need(type(p) is dict and set(p)==_POS and type(m) is dict and set(m)==_MARKET,'POSITION_SCHEMA')
        need(integer(p['trade_id']) and p['trade_id'] not in ids and type(p['symbol']) is str and
             0<len(p['symbol'])<=100 and p['symbol'] not in symbols and
             all(hex64(p[k]) and p[k]==m[k] for k in ('binding','account_row_sha')) and
             p['trade_id']==m['trade_id'] and p['symbol']==m['symbol'],'POSITION_IDENTITY')
        ids.add(p['trade_id']);symbols.add(p['symbol'])
        hard,floor,mature=payload_state(p['payload'],last)
        need(hex64(m['payload_sha']) and digest(p['payload'].encode())==m['payload_sha'],'CHECKPOINT_IDENTITY')
        need(m['bar_open_ms']==close-MINUTE and m['bar_close_ms']==close and integer(m['received_ms']) and
             close<=m['received_ms']<=observed and num(m['price']) and m['price']>0,'MARKET_CLOCK_OR_PRICE')
        features(m,close,observed)
        risk='hard-stop-at-or-below' if m['price']<=hard else 'prior-floor-at-or-below' if m['price']<=floor else 'mature-line-at-or-below' if m['price']<=mature else 'above-retained-thresholds'
        receipts.append({'trade_id':p['trade_id'],'payload_sha':m['payload_sha'],'account_row_sha':p['account_row_sha'],'feature_sha':m['feature_sha'],'risk_observation':risk})
    return {'schema':'c11-paper-outage-validation-only-v1','status':'synthetic-contract-only' if synthetic else 'evidence-integrity-validated-owner-review-required',
            'checkpoint_evidence_sha':checkpoint_sha,'observation_evidence_sha':observed_sha,'account_ledger_sha':b['ledger_sha'],
            'gap':{'first_missing_close':first,'end_exclusive':close,'unobserved_minutes':(close-first)//MINUTE},
            'observed_ms':observed,'positions':receipts,'native_restore_proved':False,'venue_provenance_proved':False,
            'activation_authorized':False,'historical_decisions_created':0,'fills_created':0,'ledger_writes':0}

def native_contract(checkpoint_bytes,checkpoint_sha):
    """Re-read only exact serialized holdings through the existing native API."""
    try:
        from causal_exit_basis import Holding
    except ImportError as e:
        raise IncidentRefused('NATIVE_CONTRACT_UNAVAILABLE') from e
    b=parse(checkpoint_bytes,checkpoint_sha)
    for p in b['positions']:
        try:
            h=Holding.restore(p['payload'])
            hard,floor,_=payload_state(p['payload'],b['last_observed_close'])
            need(h.pack()==p['payload'] and h.old.held and not h.blocked and not h.queue() and
                 not h.old.pending and not h.atr.pending and h.old.hard_stop==hard and h.floor()==floor,
                 'NATIVE_CONTRACT_REFUSED')
        except Exception as e:
            raise IncidentRefused('NATIVE_CONTRACT_REFUSED') from e

def validate_incident(checkpoint_bytes,observed_bytes,*,checkpoint_sha,observed_sha):
    """Current wall clock only; integrity result is not authorization or native restoration."""
    receipt=_validate(checkpoint_bytes,observed_bytes,checkpoint_sha=checkpoint_sha,observed_sha=observed_sha,
                     now_ms=time.time_ns()//1_000_000,synthetic=False)
    native_contract(checkpoint_bytes,checkpoint_sha)
    receipt['native_restore_proved']=True
    return receipt


def _continuation_plan(checkpoint_bytes, observed_bytes, *, checkpoint_sha, observed_sha, now_ms, synthetic):
    """Plan a two-holding clock bridge only; no historical state or trade is created.

    A plan is never a startup authorization or a market execution decision. In
    particular, a price point does not establish all intraminute venue evidence.
    The native acceptance and operational writer must separately prove that.
    """
    receipt = _validate(checkpoint_bytes, observed_bytes, checkpoint_sha=checkpoint_sha,
                        observed_sha=observed_sha, now_ms=now_ms, synthetic=synthetic)
    base = parse(checkpoint_bytes, checkpoint_sha)
    observed = parse(observed_bytes, observed_sha)
    close = observed['recovery_close']
    plan = dict(receipt, status='isolated-continuation-plan-only', proposed_states=[],
                requires_current_venue=True, native_proposal_roundtrip=False)
    # A current observed stop in either position is not permission to advance
    # either incumbent clock. The whole pair is held for the native exit path.
    if any(p['risk_observation'] != 'above-retained-thresholds' for p in receipt['positions']):
        plan['status'] = 'current-risk-close-review-required'
        return plan
    for p in base['positions']:
        prior = payload_state(p['payload'], base['last_observed_close'])
        original = json.loads(p['payload'], object_pairs_hook=pairs)
        original['old']['last_E'] = close
        original['atr']['last_E'] = close
        payload = json.dumps(original, sort_keys=True, allow_nan=False)
        need(payload_state(payload, close) == prior, 'OUTAGE_PLAN_RISK_CHANGED')
        plan['proposed_states'].append(dict(trade_id=p['trade_id'], binding=p['binding'],
            account_row_sha=p['account_row_sha'], incumbent_hash=digest(p['payload'].encode()),
            proposed_payload=payload, proposed_payload_sha=digest(payload.encode()),
            original_last_close=base['last_observed_close'], proposed_active=close))
    return plan


def plan_current_incident(checkpoint_bytes, observed_bytes, *, checkpoint_sha, observed_sha):
    """Real-clock native read-only continuation proposal for independent review."""
    now = time.time_ns() // 1_000_000
    plan = _continuation_plan(checkpoint_bytes, observed_bytes, checkpoint_sha=checkpoint_sha,
                              observed_sha=observed_sha, now_ms=now, synthetic=False)
    native_contract(checkpoint_bytes, checkpoint_sha)
    from causal_exit_basis import Holding
    for item in plan['proposed_states']:
        try:
            state = Holding.restore(item['proposed_payload'])
            need(state.pack() == item['proposed_payload'], 'OUTAGE_PLAN_NATIVE_REFUSED')
        except Exception as e:
            raise IncidentRefused('OUTAGE_PLAN_NATIVE_REFUSED') from e
    need(time.time_ns() // 1_000_000 < plan['gap']['end_exclusive'] + MINUTE, 'OUTAGE_OR_CURRENT_CLOCK')
    plan['native_restore_proved'] = True
    plan['native_proposal_roundtrip'] = bool(plan['proposed_states'])
    return plan


def _commit_dual_outage_proposal(db, plan, *, verify_context, now):
    """Atomic native-risk checkpoint commit primitive, not an activation entry.

    The native selected writer must independently establish signed incident
    authorization, same account and current venue protection in verify_context.
    This primitive never opens an account or touches trades, orders or intents.
    Both CAS changes and both gap audit rows commit or neither does.
    """
    need(type(plan) is dict and plan.get('status') == 'isolated-continuation-plan-only'
         and plan.get('activation_authorized') is False
         and plan.get('native_restore_proved') is True
         and plan.get('native_proposal_roundtrip') is True
         and plan.get('ledger_writes') == plan.get('fills_created') == plan.get('historical_decisions_created') == 0
         and callable(verify_context) and callable(now) and not db.in_transaction,
         'OUTAGE_COMMIT_SCOPE')
    states=plan.get('proposed_states');gap=plan.get('gap')
    need(type(states) is list and len(states)==2 and type(gap) is dict
         and len({x.get('trade_id') for x in states})==2, 'OUTAGE_COMMIT_SCOPE')
    close=gap['end_exclusive']; first=gap['first_missing_close']
    need(integer(close) and integer(first) and first%MINUTE==close%MINUTE==0
         and close>first and gap['unobserved_minutes']==(close-first)//MINUTE,
         'OUTAGE_COMMIT_GAP')
    need(close <= now() < close+MINUTE, 'OUTAGE_OR_CURRENT_CLOCK')
    verify_context()
    db.execute('BEGIN IMMEDIATE')
    try:
        db.execute('CREATE TABLE IF NOT EXISTS c11_paper_outage_resume_audit ('
                   'trade_id INTEGER PRIMARY KEY,binding TEXT NOT NULL,payload TEXT NOT NULL)')
        for state in states:
            trade_id=state['trade_id']; binding=state['binding']; incumbent=state['incumbent_hash']; proposed=state['proposed_payload']
            need(integer(trade_id) and hex64(binding) and hex64(incumbent) and hex64(state['account_row_sha'])
                 and type(proposed) is str and digest(proposed.encode())==state['proposed_payload_sha']
                 and state['original_last_close']==first-MINUTE and state['proposed_active']==close,'OUTAGE_COMMIT_SCOPE')
            row=db.execute('SELECT binding,payload FROM c11_holding WHERE trade_id=?',(trade_id,)).fetchone()
            need(row is not None and row[0]==binding and type(row[1]) is str and digest(row[1].encode())==incumbent,
                 'OUTAGE_COMMIT_INCUMBENT_CHANGED')
            prior=json.loads(row[1],object_pairs_hook=pairs);target=json.loads(proposed,object_pairs_hook=pairs)
            need(payload_state(row[1],first-MINUTE)==payload_state(proposed,close),'OUTAGE_PLAN_RISK_CHANGED')
            prior['old']['last_E']=close;prior['atr']['last_E']=close
            need(prior==target,'OUTAGE_PLAN_RISK_CHANGED')
            audit=json.dumps(dict(schema='c11-paper-outage-no-fill-v1',gap=gap,
                checkpoint_evidence_sha=plan['checkpoint_evidence_sha'],observation_evidence_sha=plan['observation_evidence_sha'],
                account_row_sha=state['account_row_sha'],incumbent_hash=incumbent,
                proposed_payload_sha=state['proposed_payload_sha']),sort_keys=True,allow_nan=False)
            inserted=db.execute('INSERT OR IGNORE INTO c11_paper_outage_resume_audit VALUES (?,?,?)',(trade_id,binding,audit))
            need(inserted.rowcount==1,'OUTAGE_COMMIT_ALREADY_CONSUMED')
            changed=db.execute('UPDATE c11_holding SET payload=? WHERE trade_id=? AND binding=? AND payload=?',
                               (proposed,trade_id,binding,row[1]))
            need(changed.rowcount==1,'OUTAGE_COMMIT_INCUMBENT_CHANGED')
        verify_context()
        need(close <= now() < close+MINUTE,'OUTAGE_OR_CURRENT_CLOCK')
        db.commit()
    except BaseException:
        db.rollback()
        raise
