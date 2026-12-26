"""Independent supplemental evidence verifier. No issuer, activation or writes.

A V1 selected grant is unchanged; a separately signed receipt cannot grant
authority, replace any native role/boot/instance check or prove market facts.
"""
from hashlib import sha256
from binding import canonical, load
import operational_selected_grant as selected

SCHEMA='C11_OPERATIONAL_OUTAGE_EVIDENCE_V1'
RELEASE_DOMAIN=b'C11/OPERATIONAL-SAME-ACCOUNT-OUTAGE-EVIDENCE-RELEASE/V1\x00'
OWNER_DOMAIN=b'C11/OPERATIONAL-SAME-ACCOUNT-OUTAGE-EVIDENCE-OWNER/V1\x00'
SCOPE=selected.INSTANCE_BINDINGS
FIELDS=SCOPE|{'schema','grant_sha','owner_boot_sha','owner_instance_sha','role_sha','outage_evidence_sha','issued_ms','expires_ms'}

def digest(raw):
    return sha256(raw).hexdigest()

def verify_outage_supplement(raw,release_signature,owner_signature,*,grant_raw,grant_signature,
        role_raw,role_signature,role_policy_signature,approved_role_sha,boot_raw,boot_signature,
        instance_raw,instance_signature,release_key,policy_key,expected,cgroup,local,
        expected_host,expected_daemon,challenge,now,expected_evidence_sha):
    """Verify all original V1 evidence before the additional dual-signed scope.

    Expected evidence SHA is supplied by independent owner verification, never
    derived from the supplemental record itself. No positive result authorizes
    state mutation, activation, or a market decision.
    """
    selected.require(release_key!=policy_key and selected._supported_pin(release_key)
                     and selected._supported_pin(policy_key) and selected._hex(expected_evidence_sha))
    grant=selected.verify(grant_raw,grant_signature,release_key=release_key,expected=expected,cgroup=cgroup,now=now)
    selected.require(grant['dry_run'] is True and grant['wallet_usdt']==1000 and grant['held_count']==2 and grant['role']=='candidate')
    grant_sha=digest(grant_raw)
    selected.verify_role(role_raw,role_signature,public_key=release_key,approved_sha=approved_role_sha,
                         grant=grant,policy_key=policy_key,policy_signature=role_policy_signature)
    selected.verify_boot(boot_raw,boot_signature,policy=policy_key,row=grant,grant_sha=grant_sha)
    instance=selected.verify_private_instance(instance_raw,instance_signature,policy=policy_key,grant=grant,
        grant_sha=grant_sha,local=local,expected_host=expected_host,expected_daemon=expected_daemon,challenge=challenge,now=now)
    selected.require(type(raw) is bytes and 0<len(raw)<=8192)
    row=load(raw,8192)
    selected.require(type(row) is dict and set(row)==FIELDS and canonical(row)==raw and row['schema']==SCHEMA
        and all(row[k]==grant[k] for k in SCOPE)
        and row['grant_sha']==grant_sha and row['owner_boot_sha']==digest(boot_raw)
        and row['owner_instance_sha']==digest(instance_raw) and row['role_sha']==approved_role_sha
        and row['outage_evidence_sha']==expected_evidence_sha
        and type(row['issued_ms']) is int and type(row['expires_ms']) is int
        and instance['issued_ms']<=row['issued_ms']<=now<row['expires_ms']<=instance['expires_ms']
        and selected._verify_signature(release_key,release_signature,RELEASE_DOMAIN+raw) is True
        and selected._verify_signature(policy_key,owner_signature,OWNER_DOMAIN+raw) is True)
    return {'schema':'C11_OUTAGE_SUPPLEMENT_VERIFIED_ONLY_V1','supplement_sha':digest(raw),
            'grant_sha':grant_sha,'outage_evidence_sha':expected_evidence_sha,
            'activation_authorized':False,'ledger_writes':0,'venue_provenance_proved':False}
