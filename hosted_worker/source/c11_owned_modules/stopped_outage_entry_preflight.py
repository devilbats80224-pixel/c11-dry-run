"""Read-only entry preflight; no current issuer/venue enrollment, no activation.

Never calls PaperState or exposes a CAS callback. The original ordinary path
must remain unchanged. A successful signature check is not a venue proof.
"""
from hashlib import sha256
import time
from binding import canonical
from bridge_protocol import Refused
from operational_outage_supplement import verify_outage_supplement
from stopped_outage_attestation import verify_stopped_outage_attestation

CHAIN_FIELDS = frozenset(('grant_raw','grant_signature','role_raw','role_signature','role_policy_signature',
    'approved_role_sha','boot_raw','boot_signature','instance_raw','instance_signature','release_key','policy_key',
    'expected','cgroup','local','expected_host','expected_daemon','challenge'))
FIELDS = frozenset(('chain','supplement','supplement_release_signature','supplement_owner_signature',
    'attestation','attestation_release_signature','attestation_owner_signature','observed_stopped_raw',
    'observed_inert_raw','expected_evidence','checkpoint_bytes','observed_bytes','checkpoint_sha','observed_sha'))


def _need(ok, reason):
    if not ok:
        raise Refused(reason)


def _sha(raw):
    return sha256(raw).hexdigest()


def preflight_stopped_outage_entry(evidence):
    """Only the independently enrolled acquisition could supply real evidence.

    The detached envelope is not an acquisition API. Both signed receipts bind
    the same original selected chain and exact independent outage evidence.
    The current repository does not implement a reviewed actual venue-provenance
    authority. Consequently even complete evidence integrity remains held.
    This function cannot return an authorization or call a write primitive.
    """
    _need(type(evidence) is dict and set(evidence)==FIELDS, 'C11_OUTAGE_PREFLIGHT_EVIDENCE')
    chain=evidence['chain']; expected=evidence['expected_evidence']
    _need(type(chain) is dict and set(chain)==CHAIN_FIELDS and type(expected) is dict,
          'C11_OUTAGE_PREFLIGHT_EVIDENCE')
    from paper_incident_validation import plan_current_incident
    from stopped_outage_attestation import EVIDENCE_FIELDS
    _need(set(expected)==EVIDENCE_FIELDS and type(evidence['checkpoint_bytes']) is bytes
          and type(evidence['observed_bytes']) is bytes and len(evidence['checkpoint_bytes'])<=262144
          and len(evidence['observed_bytes'])<=262144
          and evidence['checkpoint_sha']==expected['checkpoint_sha']==_sha(evidence['checkpoint_bytes'])
          and evidence['observed_sha']==_sha(evidence['observed_bytes']), 'C11_OUTAGE_PREFLIGHT_SOURCE')
    # This is the proposed closed evidence commitment for a future issuer.
    # It binds the actual observation bytes separately from the independently
    # reviewed venue receipt SHA; it does not assert either is genuine.
    commitment={'schema':'C11_OUTAGE_ENTRY_EVIDENCE_COMMITMENT_V1','observed_sha':evidence['observed_sha'],
                **{k:expected[k] for k in EVIDENCE_FIELDS if k!='outage_evidence_sha'}}
    _need(_sha(canonical(commitment))==expected['outage_evidence_sha'], 'C11_OUTAGE_PREFLIGHT_COMMITMENT')
    now=time.time_ns()//1_000_000
    first=verify_outage_supplement(evidence['supplement'],evidence['supplement_release_signature'],
        evidence['supplement_owner_signature'],**chain,now=now,expected_evidence_sha=expected['outage_evidence_sha'])
    second=verify_stopped_outage_attestation(evidence['attestation'],evidence['attestation_release_signature'],
        evidence['attestation_owner_signature'],**chain,now=now,observed_stopped_raw=evidence['observed_stopped_raw'],
        observed_inert_raw=evidence['observed_inert_raw'],expected_evidence=expected)
    _need(first['grant_sha']==second['grant_sha']==_sha(chain['grant_raw']) and
          first['outage_evidence_sha']==second['outage_evidence_sha']==expected['outage_evidence_sha'] and
          all(r['activation_authorized'] is False and r['ledger_writes']==0 and r['venue_provenance_proved'] is False
              for r in (first,second)), 'C11_OUTAGE_PREFLIGHT_BINDING')
    plan=plan_current_incident(evidence['checkpoint_bytes'],evidence['observed_bytes'],
        checkpoint_sha=evidence['checkpoint_sha'],observed_sha=evidence['observed_sha'])
    _need(plan['native_restore_proved'] is True and plan['activation_authorized'] is False and
          plan['ledger_writes']==0 and plan['checkpoint_evidence_sha']==evidence['checkpoint_sha'] and
          plan['observation_evidence_sha']==evidence['observed_sha'], 'C11_OUTAGE_PREFLIGHT_NATIVE')
    # There is no enrolled real venue verifier and no independently acquired
    # selected-instance/owner transport in the current deployed code. Never
    # replace those duties with signed booleans, a callback, or a digest.
    raise Refused('C11_OUTAGE_CURRENT_VENUE_PROVENANCE_UNAVAILABLE')
