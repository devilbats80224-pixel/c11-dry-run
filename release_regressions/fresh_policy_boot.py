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
_DENIED='C11_PROTECTED_FRESH_BOOTSTRAP_REFUSED'
_HEX=re.compile(r'[a-f0-9]{64}')


def serve_protected_fresh_attach(*, review, scope, receipt, signature, read_enrolled_roles,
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
                or any(type(v) is not str or not re.fullmatch('04[a-f0-9]{128}',v) for v in roles.values())
                or roles['release_public_key']==roles['policy_public_key']):
            raise PermissionError(_DENIED)
        desired=dict(schema='C11_FRESH_PROTECTED_INSTALLED_V1',label=LABEL,state='active',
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
