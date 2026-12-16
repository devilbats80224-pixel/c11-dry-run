"""Separately enrolled host boundary for one stopped, verified fresh attach.

There is deliberately no CLI environment, arbitrary mount, inherited old
policy or default registry. A protected operator's installed service supplies
the independent artifact/registration readback, scoped attachment and role
handles. Importing this module cannot start Docker or install any service.
"""
from hashlib import sha256
import re
from independent_release_review import digest,prepare_fresh_authorization_expectation
from launcher_policy_relay import FreshEpochAttachSession,bind_verified_fresh_epoch_broker

LABEL='org.pokadot.paper-fresh-release'
A1_LABEL='c11-a1-guarded-fresh-paper'
_DENIED='C11_PROTECTED_FRESH_BOOTSTRAP_REFUSED'
_HEX=re.compile(r'[a-f0-9]{64}')


def serve_protected_fresh_attach(**prepared):
    """Existing Mac Developer ID path; not required by the Linux A1 path."""
    return _serve_protected_fresh_attach(label=LABEL,pin_pattern=r'04[a-f0-9]{128}',**prepared)


def serve_a1_guarded_fresh_attach(*, read_operator_review, read_final_oci, read_account_proof,
                                 review,scope,staged_attach,**prepared):
    """Reuse independently reviewed A1 OCI + on-host operator controls.

    This is called after the operator's guarded stop and only for the pinned
    original A1 attach. Nothing here stops/starts Docker or opens signer keys.
    """
    from copy import deepcopy
    review,scope,staged_attach=map(deepcopy,(review,scope,staged_attach))
    bindings=review['bindings']
    expected_operator=dict(schema='C11_A1_OPERATOR_FRESH_CUTOVER_REVIEW_V1',
       operation='paper_only_fresh_epoch',state='approved_fresh_scope',
       review_sha256=digest(review),scope_sha256=digest(scope),
       incumbent_backup_sha256=bindings['old_backup'],fresh_volume_identity=scope['new_volume_identity'],
       candidate_base_image=bindings['candidate_base_image'],final_runtime_image=staged_attach['runtime_image'])
    def assert_protected_host():
        if (read_operator_review()!=expected_operator or read_final_oci()!=dict(
            state='C11_A1_ATTESTED_FINAL_IMAGE_VERIFIED',candidate_base_image=bindings['candidate_base_image'],
            ci_evidence=bindings['ci_evidence'],runtime_image=staged_attach['runtime_image'],
            runtime_scope_sha256=digest(scope),rollback_image=bindings['rollback_image'])):
            raise PermissionError(_DENIED)
        accounts=read_account_proof()
        exact=dict(state='C11_A1_FRESH_TARGET_AND_OLD_ARCHIVE_RECONCILED',
            incumbent_backup_sha256=bindings['old_backup'],new_volume_identity=scope['new_volume_identity'],
            zero_rows_proof_sha256=scope['native_row_zero_proof_sha'],old_writer_count=0,
            fresh_writer_count=1,positions_open=0,orders_pending=0,unconfirmed=0)
        if (type(accounts) is not dict or accounts!=exact or
            any(type(accounts[k]) is not int for k in ('old_writer_count','fresh_writer_count',
                                                       'positions_open','orders_pending','unconfirmed'))):
            raise PermissionError(_DENIED)
    assert_protected_host()
    read_registration=prepared.pop('read_installed_registration')
    def registration():
        assert_protected_host()
        return read_registration()
    return _serve_protected_fresh_attach(label=A1_LABEL,pin_pattern=r'[a-f0-9]{64}',
        review=review,scope=scope,staged_attach=staged_attach,read_installed_registration=registration,**prepared)


def _serve_protected_fresh_attach(*, label, pin_pattern, review, scope, receipt, signature, read_enrolled_roles,
                                 read_installed_registration, read_artifact_hashes, read_policy,
                                 read_attach, staged_attach, request_fd, reply_fd, diagnostic_fd,
                                 native_verify, native_policy_sign, open_registry, clock_ms, timeout_s=45):
    """Qualify actual fresh attach via protected host callbacks, then normal relay.

    The worker does not choose these callbacks or present the installed
    registration. Neither a signed intent nor staged configuration alone is
    adequate. The returned observation is native loop entry, not real-close
    or launch/position reconciliation.
    """
    def registration():
        installed=read_installed_registration()
        roles=read_enrolled_roles()
        hashes=read_artifact_hashes()
        keys={'service_artifact_sha256','native_release_signer_sha256','native_policy_signer_sha256',
              'native_verifier_sha256','fresh_registry_schema_sha256'}
        if (type(hashes) is not dict or set(hashes)!=keys
                or any(type(v) is not str or not _HEX.fullmatch(v) for v in hashes.values())
                or type(roles) is not dict or set(roles)!={'release_public_key','policy_public_key'}
                or any(type(v) is not str or not re.fullmatch(pin_pattern,v) for v in roles.values())
                or roles['release_public_key']==roles['policy_public_key']):
            raise PermissionError(_DENIED)
        desired=dict(schema='C11_FRESH_PROTECTED_INSTALLED_V1',label=label,state='active',
                     reviewed_artifacts_sha256=digest(hashes),role_pins_sha256=digest(roles),
                     approved_review_sha256=digest(review),scope_sha256=digest(scope))
        if type(installed) is not dict or installed!=desired:
            raise PermissionError(_DENIED)
        return installed,roles

    installed,roles=registration()
    policy=read_policy()
    expected=prepare_fresh_authorization_expectation(review=review,scope=scope,policy=policy,
                                                       now_ms=clock_ms())['expected']
    release_key=bytes.fromhex(roles['release_public_key'])
    policy_key=bytes.fromhex(roles['policy_public_key'])
    if (type(staged_attach) is not dict or staged_attach.get('new_volume_identity')!=scope['new_volume_identity']
            or staged_attach.get('publication_binding')!=scope['publication_binding']):
        raise PermissionError(_DENIED)

    def recheck():
        if registration()!=(installed,roles):
            raise PermissionError(_DENIED)

    def live_attach():
        recheck()
        return read_attach()

    def live_policy():
        recheck()
        return read_policy()

    def verify_ticket(data,signed,exact,now):
        recheck()
        return native_verify(data,signed,release_key,exact,now) is True

    def sign_current(body):
        recheck()
        signed=native_policy_sign(body,policy_key)
        recheck()
        return signed

    broker=bind_verified_fresh_epoch_broker(receipt,signature,expected=expected,read_policy=live_policy,
        verify_ticket=verify_ticket,sign_policy=sign_current,now_ms=clock_ms,open_registry=open_registry)
    session=FreshEpochAttachSession(sha256(receipt).hexdigest(),broker=broker,
                                    approved_binding=staged_attach,read_binding=live_attach)
    return session.await_native_run(request_fd,reply_fd,diagnostic_fd,timeout_s=timeout_s)
