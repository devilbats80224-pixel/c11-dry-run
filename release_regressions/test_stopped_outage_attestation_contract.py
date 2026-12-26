"""Synthetic specification test only; no runtime/issuer entry or real keys."""
from copy import deepcopy
import hashlib
import json
import unittest


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def check_contract(record, independent, *, now):
    """Model the preconditions, not an attestation or signature verification.

    The synthetic caller supplies independent observations. Production must
    acquire them under the existing owner-controlled physical custody, and
    validate actual distinct-purpose signatures with enrolled public pins.
    This helper is deliberately test-only; no result authorizes any action.
    """
    if type(record) is not dict or type(independent) is not dict or record is independent or type(now) is not int:
        return False
    if set(record) != {'schema', 'predecessor', 'checkpoint', 'instance', 'role'} or set(independent) != set(record):
        return False
    if record['schema'] != 'SYNTHETIC_STOPPED_OUTAGE_PRECONDITIONS_V1':
        return False
    if canonical(record) != canonical(independent):
        return False
    p, c, i, r = (record[k] for k in ('predecessor','checkpoint','instance','role'))
    if not all(type(x) is dict for x in (p,c,i,r)):
        return False
    if set(p) != {'cid','image','running','pid','restart','state','ledger','journal','writer','control'}:
        return False
    if set(c) != {'evidence_sha','backup_sha','venue_sha','state','ledger','journal','writer','control','unconfirmed_intents','writer_count','held_count','wallet_usdt','dry_run'}:
        return False
    if set(i) != {'cid','state','ledger','journal','writer','control','inert','challenge','grant_nonce','issued_ms','expires_ms','instance_sha'}:
        return False
    if set(r) != {'release_pin','policy_pin','grant_sha','role_sha','boot_sha','purpose'}:
        return False
    def sha(value):
        return type(value) is str and len(value)==64 and all(x in '0123456789abcdef' for x in value)
    if not all(sha(v) for v in (p['cid'],p['image'],c['evidence_sha'],c['backup_sha'],c['venue_sha'],i['cid'],i['challenge'],i['grant_nonce'],i['instance_sha'],r['release_pin'],r['policy_pin'],r['grant_sha'],r['role_sha'],r['boot_sha'])):
        return False
    ids = [p[k] for k in ('state','ledger','journal','writer','control')]
    if not all(type(x) is list and len(x)==2 and all(type(a) is int and a>0 for a in x) for x in ids):
        return False
    if len({tuple(x) for x in ids})!=len(ids) or not all(p[k]==c[k]==i[k] for k in ('state','ledger','journal','writer','control')):
        return False
    return (p['running'] is False and type(p['pid']) is int and p['pid']==0 and p['restart']=='no'
            and c['dry_run'] is True and type(c['wallet_usdt']) is int and c['wallet_usdt']==1000
            and type(c['held_count']) is int and c['held_count']==2
            and type(c['unconfirmed_intents']) is int and c['unconfirmed_intents']==0
            and type(c['writer_count']) is int and c['writer_count']==0
            and i['inert'] is True and i['cid']!=p['cid'] and i['challenge']!=i['grant_nonce']
            and type(i['issued_ms']) is int and type(i['expires_ms']) is int
            and 0<i['issued_ms']<=now<i['expires_ms']<=i['issued_ms']+30_000
            and r['release_pin']!=r['policy_pin'] and r['purpose']=='SYNTHETIC_STOPPED_OUTAGE_EVIDENCE_ONLY')


def fixture():
    h=lambda value: hashlib.sha256(value.encode()).hexdigest()
    ids={k:[17,n] for n,k in enumerate(('state','ledger','journal','writer','control'),1)}
    return {'schema':'SYNTHETIC_STOPPED_OUTAGE_PRECONDITIONS_V1',
            'predecessor': dict(ids,cid=h('old'),image=h('old-image'),running=False,pid=0,restart='no'),
            'checkpoint': dict(ids,evidence_sha=h('checkpoint'),backup_sha=h('backup'),venue_sha=h('venue'),unconfirmed_intents=0,writer_count=0,held_count=2,wallet_usdt=1000,dry_run=True),
            'instance': dict(ids,cid=h('new'),inert=True,challenge=h('challenge'),grant_nonce=h('nonce'),issued_ms=1000,expires_ms=31_000,instance_sha=h('instance')),
            'role': {'release_pin':h('synthetic-release'), 'policy_pin':h('synthetic-policy'),'grant_sha':h('grant'),'role_sha':h('role'),'boot_sha':h('boot'),'purpose':'SYNTHETIC_STOPPED_OUTAGE_EVIDENCE_ONLY'}}


class StoppedOutageContract(unittest.TestCase):
    def test_exact_synthetic_positive_and_foreign_evidence(self):
        row=fixture(); self.assertTrue(check_contract(row,fixture(),now=2000))
        for section, fields in (('predecessor',('cid','image','ledger','control')),('checkpoint',('evidence_sha','backup_sha','venue_sha')),('instance',('cid','instance_sha','challenge')),('role',('grant_sha','role_sha','boot_sha','release_pin','policy_pin'))):
            for field in fields:
                with self.subTest(section=section,field=field):
                    bad=fixture();bad[section][field]='f'*64
                    self.assertFalse(check_contract(bad,row,now=2000))

    def test_even_matching_synthetic_observations_reject_invalid_state(self):
        for section,field,value in (('predecessor','running',True),('predecessor','pid',5),('predecessor','restart','always'),('checkpoint','dry_run',False),('checkpoint','wallet_usdt',100),('checkpoint','held_count',1),('checkpoint','unconfirmed_intents',1),('checkpoint','writer_count',1),('instance','inert',False),('instance','expires_ms',31_001),('role','purpose','ordinary')):
            with self.subTest(section=section,field=field):
                row=fixture();row[section][field]=value
                self.assertFalse(check_contract(row,deepcopy(row),now=2000))
        row=fixture(); row['role']['policy_pin']=row['role']['release_pin']; self.assertFalse(check_contract(row,deepcopy(row),now=2000))
        row=fixture(); row['instance']['challenge']=row['instance']['grant_nonce']; self.assertFalse(check_contract(row,deepcopy(row),now=2000))
        row=fixture(); row['instance']['ledger']=[18,99]; self.assertFalse(check_contract(row,deepcopy(row),now=2000))
        row=fixture(); self.assertFalse(check_contract(row,deepcopy(row),now=31_000)); self.assertFalse(check_contract(row,deepcopy(row),now=999))

    def test_no_self_attestation_or_unknown_field(self):
        row=fixture(); self.assertFalse(check_contract(row,None,now=2000)); self.assertFalse(check_contract(row,row,now=2000))
        row['activation_authorized']=True; self.assertFalse(check_contract(row,deepcopy(row),now=2000))


if __name__=='__main__':
    unittest.main()
