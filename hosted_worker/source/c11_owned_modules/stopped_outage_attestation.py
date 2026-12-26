"""Read-only, non-activating verifier; not enrolled or called by runtime.

Caller must supply independent owner observations and existing enrolled public
role pins. This module does not acquire, attest or bless those observations.
"""
from hashlib import sha256
from binding import canonical, load
import operational_selected_grant as selected

SCHEMA = 'C11_STOPPED_OUTAGE_ATTESTATION_EVIDENCE_V1'
RELEASE_DOMAIN = b'C11/STOPPED-OUTAGE-EVIDENCE-RELEASE/V1\x00'
OWNER_DOMAIN = b'C11/STOPPED-OUTAGE-EVIDENCE-OWNER/V1\x00'
IDENTITIES = ('control','state','reservation','writer','ledger','journal')
STOP_FIELDS = frozenset(IDENTITIES) | {'cid','image','running','pid','restart_policy','writer_count','unconfirmed_intents','observed_ms'}
INERT_FIELDS = {'cid','image','instance_sha','challenge','inert','state_opened','writer_count','observed_ms',*selected.INSTANCE_LOCAL}
EVIDENCE_FIELDS = {'inert_observation_sha','checkpoint_sha','backup_sha','venue_receipt_sha','stopped_observation_sha','outage_evidence_sha'}
FIELDS = EVIDENCE_FIELDS | {'schema','grant_sha','boot_sha','role_sha','instance_sha','challenge','issued_ms','expires_ms'}


def _sha(data):
    return sha256(data).hexdigest()


def verify_stopped_outage_attestation(raw, release_signature, owner_signature, *,
        grant_raw, grant_signature, role_raw, role_signature, role_policy_signature,
        approved_role_sha, boot_raw, boot_signature, instance_raw, instance_signature,
        release_key, policy_key, expected, cgroup, local, expected_host, expected_daemon,
        challenge, now, observed_stopped_raw, observed_inert_raw, expected_evidence):
    """Verify detached evidence against the independent existing V1 chain.

    `observed_stopped_raw` is a canonical owner observation; `expected_evidence`
    must come from independent checkpoint/backup/venue validation, never this
    envelope. `local`/host/daemon/challenge must be from the independent private
    instance ceremony. Verification alone cannot prove the acquisition or
    current venue facts, authorize activation, or open/modify state.
    """
    need = selected.require
    need(type(expected_evidence) is dict and set(expected_evidence)==EVIDENCE_FIELDS
         and all(selected._hex(v) for v in expected_evidence.values())
         and selected._supported_pin(release_key) and selected._supported_pin(policy_key)
         and release_key != policy_key)
    grant=selected.verify(grant_raw,grant_signature,release_key=release_key,expected=expected,cgroup=cgroup,now=now)
    need(grant['role']=='candidate' and grant['dry_run'] is True and grant['wallet_usdt']==1000 and grant['held_count']==2)
    grant_sha=_sha(grant_raw)
    selected.verify_role(role_raw,role_signature,public_key=release_key,approved_sha=approved_role_sha,
                         grant=grant,policy_key=policy_key,policy_signature=role_policy_signature)
    selected.verify_boot(boot_raw,boot_signature,policy=policy_key,row=grant,grant_sha=grant_sha)
    instance=selected.verify_private_instance(instance_raw,instance_signature,policy=policy_key,grant=grant,
        grant_sha=grant_sha,local=local,expected_host=expected_host,expected_daemon=expected_daemon,challenge=challenge,now=now)
    stop=load(observed_stopped_raw,4096)
    need(set(stop)==STOP_FIELDS and canonical(stop)==observed_stopped_raw
         and stop['cid']==grant['prior_cid'] and stop['image']==grant['old_image']
         and stop['running'] is False and type(stop['pid']) is int and stop['pid']==0
         and stop['restart_policy']=='no' and type(stop['writer_count']) is int and stop['writer_count']==0
         and type(stop['unconfirmed_intents']) is int and stop['unconfirmed_intents']==0
         and all(selected._id(stop[k]) and stop[k]==grant[k] for k in IDENTITIES)
         and type(stop['observed_ms']) is int and 0<grant['issued_ms']<=stop['observed_ms']<=instance['issued_ms']
         and _sha(observed_stopped_raw)==expected_evidence['stopped_observation_sha']
         and grant['backup_sha']==expected_evidence['backup_sha'])
    inert=load(observed_inert_raw,4096)
    need(set(inert)==INERT_FIELDS and canonical(inert)==observed_inert_raw
         and inert['cid']==grant['cid'] and inert['image']==grant['image']
         and inert['instance_sha']==_sha(instance_raw) and inert['challenge']==challenge
         and inert['inert'] is True and inert['state_opened'] is False
         and type(inert['writer_count']) is int and inert['writer_count']==0
         and all(selected._id(inert[k]) and inert[k]==local[k] for k in selected.INSTANCE_LOCAL[:-1])
         and type(inert['start_ticks']) is int and inert['start_ticks']==local['start_ticks']
         and type(inert['observed_ms']) is int and instance['issued_ms']<=inert['observed_ms']<=now
         and _sha(observed_inert_raw)==expected_evidence['inert_observation_sha'])
    row=load(raw,8192)
    need(set(row)==FIELDS and canonical(row)==raw and row['schema']==SCHEMA
         and all(row[k]==expected_evidence[k] for k in EVIDENCE_FIELDS)
         and row['grant_sha']==grant_sha and row['role_sha']==approved_role_sha
         and row['boot_sha']==_sha(boot_raw) and row['instance_sha']==_sha(instance_raw)
         and row['challenge']==challenge and type(row['issued_ms']) is int and type(row['expires_ms']) is int
         and inert['observed_ms']<=row['issued_ms']<=now<row['expires_ms']<=instance['expires_ms']
         and selected._verify_signature(release_key,release_signature,RELEASE_DOMAIN+raw) is True
         and selected._verify_signature(policy_key,owner_signature,OWNER_DOMAIN+raw) is True)
    return {'schema':'C11_STOPPED_OUTAGE_VERIFIED_EVIDENCE_ONLY_V1','attestation_sha':_sha(raw),
            'grant_sha':grant_sha,'outage_evidence_sha':row['outage_evidence_sha'],
            'activation_authorized':False,'ledger_writes':0,'venue_provenance_proved':False}
