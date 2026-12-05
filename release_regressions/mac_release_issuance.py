"""A narrow standing-policy issuance transaction; never starts or stops containers."""
from copy import deepcopy
from hashlib import sha256
import json

from host_release_readiness import require
from independent_release_review import (
    current_policy_authorizer, prepare_review, protected_issue_packet,
)
from launcher_policy_relay import prepare_verified_staged_release


def issue_standing_release(*, read_evidence, read_policy, read_enrollment, verify_artifact,
                           verify_ticket, independent_signer, publish_once, clock_ms, nonce):
    """Use only independently verified evidence, fixed policy, and typed capabilities.

    The trusted host broker supplies the evidence reader, signer transaction and
    exclusive protected publisher. An unprivileged request cannot supply those
    capabilities. The publisher must recheck scope and the ledger in its lock.
    """
    refused='C11_MAC_STANDING_ISSUANCE_REFUSED'
    active=deepcopy(read_policy())
    enrolled=deepcopy(read_enrollment())
    snapshot=deepcopy(read_evidence())
    require(type(snapshot) is dict and set(snapshot)=={
        'ci','backup','current','rollback','parent','native_image','candidate_runtime',
        'catalog_digest','owner_policy_since_ms','finish_checks_ms',
    },refused)
    review=prepare_review(**{
        k:deepcopy(v) for k,v in snapshot.items() if k not in ('owner_policy_since_ms','finish_checks_ms')
    },policy=active,verify_artifact=verify_artifact)

    def recheck():
        return read_policy()==active and read_enrollment()==enrolled and read_evidence()==snapshot

    authorize=current_policy_authorizer(read_policy=read_policy,read_enrollment=read_enrollment)
    require(recheck() is True,refused)
    packet=protected_issue_packet(review,release_pin=enrolled['release_pin'],
        policy_pin=enrolled['policy_pin'],base_ms=snapshot['owner_policy_since_ms'],
        checked_ms=snapshot['finish_checks_ms'],clock_ms=clock_ms(),ttl_ms=60_000,
        nonce=nonce,record_authorizes=authorize)
    require(recheck() is True,refused)
    signature=independent_signer(packet)
    require(recheck() is True,refused)
    ticket=bytes.fromhex(json.loads(packet)['ticket_hex'])
    staged=prepare_verified_staged_release(ticket,signature,expected=review['bindings'],
        release_key=bytes.fromhex(enrolled['release_pin']),now_ms=clock_ms(),verify_ticket=verify_ticket)
    require(recheck() is True and publish_once(staged,recheck) is True,refused)
    return {'state':'C11_STANDING_RELEASE_STAGED_NOT_LAUNCHED',
            'staged_sha256':sha256(staged).hexdigest()}


def issue_requested_release(raw, *, read_protected_evidence, transaction, read_policy,
                            read_enrollment, verify_artifact, verify_ticket, clock_ms):
    """A caller may select an exact protected-main commit, not supply evidence.

    The enrolled broker owns every capability here. This function does not
    install or start a service, and raw input never becomes a path or command.
    """
    import re
    import secrets

    denied = 'C11_MAC_RELEASE_REQUEST_INVALID'
    require(type(raw) is bytes and len(raw) == len(b'c11-paper-main-v1:') + 40, denied)
    match = re.fullmatch(rb'c11-paper-main-v1:([0-9a-f]{40})', raw)
    require(match is not None, denied)
    commit = match.group(1).decode('ascii')

    def evidence():
        snapshot = read_protected_evidence(commit)
        require(type(snapshot) is dict and type(snapshot.get('ci')) is dict
                and snapshot['ci'].get('merged') == commit,
                'C11_MAC_REQUESTED_COMMIT_MISMATCH')
        return snapshot

    def operation(sign, publish):
        return issue_standing_release(read_evidence=evidence, read_policy=read_policy,
            read_enrollment=read_enrollment, verify_artifact=verify_artifact,
            verify_ticket=verify_ticket, independent_signer=sign, publish_once=publish,
            clock_ms=clock_ms, nonce=secrets.token_hex(32))

    return transaction(operation)


def protected_issuance_transaction(state_fd, *, owner_uid, check_directory_acl,
                                   operation, sign_installed, retire_previous=None):
    """Connect exclusive protected files to a previously enrolled native signer.

    The broker supplies an independently verified directory descriptor and a
    signer that only reads its fixed issuance-review path. Only authorization
    records are managed here. The broker still has no container authority.
    """
    import fcntl
    import os
    import secrets
    import stat

    def trusted():
        s=os.fstat(state_fd)
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=owner_uid or s.st_mode&0o022:
            raise PermissionError('C11_MAC_ISSUANCE_STATE_DIRECTORY_UNTRUSTED')
        check_directory_acl(state_fd)

    def read(name, cap):
        try:
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=state_fd)
        except FileNotFoundError:
            return None
        try:
            st=os.fstat(fd)
            if not (stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==owner_uid
                    and stat.S_IMODE(st.st_mode)==0o444 and 0<st.st_size<=cap):
                raise PermissionError('C11_MAC_ISSUANCE_STATE_FILE_UNTRUSTED')
            with os.fdopen(os.dup(fd),'rb') as stream:
                raw=stream.read(cap+1)
            if not 0<len(raw)<=cap:
                raise PermissionError('C11_MAC_ISSUANCE_STATE_FILE_UNTRUSTED')
            return raw
        finally:
            os.close(fd)

    def make(name, raw, cap, *, replace=False):
        if type(raw) is not bytes or not 0<len(raw)<=cap:
            raise ValueError('C11_MAC_ISSUANCE_STATE_FILE_INVALID')
        scratch='.release-'+secrets.token_hex(12)
        fd=os.open(scratch,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=state_fd)
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fchmod(stream.fileno(),0o444)
                os.fsync(stream.fileno())
            if replace:
                os.replace(scratch,name,src_dir_fd=state_fd,dst_dir_fd=state_fd)
            else:
                os.link(scratch,name,src_dir_fd=state_fd,dst_dir_fd=state_fd,follow_symlinks=False)
        finally:
            try:
                os.unlink(scratch,dir_fd=state_fd)
            except FileNotFoundError:
                if not replace:
                    raise
        os.fsync(state_fd)

    trusted()
    fcntl.flock(state_fd,fcntl.LOCK_EX)
    try:
        trusted()
        old=read('staged.json',18_000)
        if read('issuance-review.json',8192) is not None:
            raise PermissionError('C11_MAC_ISSUANCE_REVIEW_ALREADY_EXISTS')
        if old is not None and (retire_previous is None or retire_previous(old) is not True):
            raise PermissionError('C11_MAC_PRIOR_STAGED_RELEASE_NOT_RETIRED')
        attempted=signed=published=False

        def sign(packet):
            nonlocal attempted,signed
            if attempted:
                raise PermissionError('C11_MAC_ONLY_ONE_SIGN_ATTEMPT')
            attempted=True
            make('issuance-review.json',packet,8192)
            try:
                raw_signature=sign_installed()
                if type(raw_signature) is not bytes or not 8<=len(raw_signature)<=72:
                    raise PermissionError('C11_MAC_SIGNER_OUTPUT_INVALID')
            finally:
                if read('issuance-review.json',8192)!=packet:
                    raise PermissionError('C11_MAC_SIGNER_REVIEW_CHANGED')
                os.unlink('issuance-review.json',dir_fd=state_fd)
                os.fsync(state_fd)
            signed=True
            return raw_signature

        def publish(raw, recheck):
            nonlocal published
            trusted()
            if not signed or published or recheck() is not True or read('staged.json',18_000)!=old:
                return False
            if old is not None and retire_previous(old) is not True:
                return False
            make('staged.json',raw,18_000,replace=old is not None)
            published=read('staged.json',18_000)==raw
            return published

        return operation(sign,publish)
    finally:
        fcntl.flock(state_fd,fcntl.LOCK_UN)


def installed_native_transaction(*, operation, approved_release_signer_sha256,
                                 retire_previous=None):
    """The fixed privileged broker's default: reuse enrollment, never prompt or re-enroll.

    The signer pin must come from the administrator's protected broker review,
    not the candidate, process environment, or worktree. Nothing is signed if
    macOS did not launch this in the authorized privileged service context.
    """
    import os
    import re
    import subprocess
    import sys
    from launcher_policy_relay import _assert_darwin_no_extended_acl, _read_protected_bytes
    from mac_policy_boot import _BASE, read_boot_enrollment

    if (sys.platform!='darwin' or os.geteuid()!=0 or type(approved_release_signer_sha256) is not str
            or not re.fullmatch(r'[a-f0-9]{64}',approved_release_signer_sha256)):
        raise PermissionError('C11_MAC_INSTALLED_ISSUER_REQUIRES_AUTHORIZED_SERVICE')
    path=_BASE+('bin','sign-independent-release')
    root=os.open('/',os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
    state=os.dup(root)
    try:
        def check():
            read_boot_enrollment(root,_assert_darwin_no_extended_acl)
            signer=_read_protected_bytes(root,path,0,_assert_darwin_no_extended_acl,limit=4*1024*1024)
            if sha256(signer).hexdigest()!=approved_release_signer_sha256:
                raise PermissionError('C11_MAC_PROTECTED_RELEASE_SIGNER_CHANGED')

        check()
        for part in _BASE:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=state)
            os.close(state)
            state=child

        def native():
            check()
            result=subprocess.run(['/'+'/'.join(path)],stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=False,timeout=8,cwd='/',
                env={'PATH':'/usr/bin:/bin'})
            if result.returncode!=0 or not re.fullmatch(rb'(?:[0-9a-f]{2}){8,72}\n',result.stdout):
                raise PermissionError('C11_MAC_INDEPENDENT_RELEASE_SIGNER_REFUSED')
            check()
            return bytes.fromhex(result.stdout.decode('ascii').rstrip())

        return protected_issuance_transaction(state,owner_uid=0,
            check_directory_acl=_assert_darwin_no_extended_acl,operation=operation,
            sign_installed=native,retire_previous=retire_previous)
    finally:
        os.close(state)
        os.close(root)
