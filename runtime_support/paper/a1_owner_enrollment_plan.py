"""Deterministic same-account enrollment byte plan. No authority or dispatch.

Only a protected root installer may obtain the live descriptor evidence and
publish these exact bytes; consumers must independently verify sealed enrollment
and same-account transition. This module never creates files, handles
credentials, changes installed.json, claims a reservation, or starts a writer.
"""
import hashlib
import json
import stat


def build_plan(*, control,state,reservation,writer,authority,registry_account):
    def identity(i):
        facts=(i.st_dev,i.st_ino)
        if (any(type(n) is not int for n in facts) or facts[0]<0 or facts[1]<1):
            raise PermissionError('PAPER_OWNER_ENROLLMENT_INODE_REFUSED')
        return facts
    def exact(i,uid,gid,mode,kind,*,size=None):
        if ((i.st_uid,i.st_gid,stat.S_IMODE(i.st_mode))!=(uid,gid,mode)
                or stat.S_IFMT(i.st_mode)!=kind
                or (kind==stat.S_IFREG and i.st_nlink!=1)
                or (size is not None and i.st_size!=size)):
            raise PermissionError('PAPER_OWNER_ENROLLMENT_MODE_REFUSED')
    for instance in (control,authority,registry_account):
        exact(instance,0,2000,0o750,stat.S_IFDIR)
    exact(state,1000,2000,0o700,stat.S_IFDIR)
    exact(reservation,0,2000,0o440,stat.S_IFREG,size=0)
    exact(writer,1000,2000,0o600,stat.S_IFREG)
    control_id,state_id,res_id,writer_id=map(identity,(control,state,reservation,writer))
    if (control_id!=identity(authority) or control_id!=identity(registry_account)
            or len({control_id,state_id,res_id,writer_id})!=4
            or res_id[0]!=control_id[0] or writer_id[0]!=state_id[0]):
        raise PermissionError('PAPER_OWNER_ENROLLMENT_ALIAS_REFUSED')
    profile=json.dumps(dict(schema='C11_SHARED_ACCOUNT_RESERVATION_V1',control=control_id,
                            state=state_id,reservation=res_id,writer=writer_id),
                       sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
    return dict(key=f'{state_id[0]:x}-{state_id[1]:x}',profile=profile,
                sha=hashlib.sha256(profile).hexdigest(),activation_authorized=False)


def _read_fixed_owner_record(directory_fd,name,*,owner=0,limit=4096):
    """Read a named pre-existing owner custody file, never create authority."""
    import os
    if type(limit) is not int or not 0<limit<=16384:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_CUSTODY_REFUSED")
    dirinfo=os.fstat(directory_fd)
    if (not stat.S_ISDIR(dirinfo.st_mode) or dirinfo.st_uid!=owner
            or stat.S_IMODE(dirinfo.st_mode)!=0o700):
        raise PermissionError("PAPER_OWNER_ENROLLMENT_CUSTODY_REFUSED")
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory_fd)
    try:
        before=os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid!=owner or before.st_nlink!=1
                or stat.S_IMODE(before.st_mode)!=0o400 or not 0<before.st_size<=limit):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_CUSTODY_REFUSED")
        raw=os.pread(fd,limit+1,0)
        after=os.fstat(fd)
        if (len(raw)!=before.st_size or not os.path.samestat(before,after)
                or not os.path.samestat(before,os.stat(name,dir_fd=directory_fd,follow_symlinks=False))
                or (before.st_mtime_ns,before.st_ctime_ns,before.st_size)!=(
                    after.st_mtime_ns,after.st_ctime_ns,after.st_size)):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_CUSTODY_REFUSED")
        row=json.loads(raw)
        if type(row) is not dict or _canonical(row)!=raw:
            raise PermissionError("PAPER_OWNER_ENROLLMENT_CUSTODY_REFUSED")
        return row
    finally:os.close(fd)


def _canonical(row):
    return json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()


def checked_owner_review(directory_fd, *, actual, now_ms):
    import os
    if os.geteuid()!=0:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_OWNER_REFUSED")
    return _checked_owner_review(directory_fd,actual=actual,now_ms=now_ms,_owner=0)


def _checked_owner_review(directory_fd, *, actual, now_ms, _owner):
    """Non-activating owner review for current observed data and release evidence.

    `actual` must come from the protected artifact verifier and the kernel
    census under the canonical writer fence, not command-line input.
    """
    row=_read_fixed_owner_record(directory_fd,"operational-enrollment-review.json",owner=_owner)
    return _verify_owner_review(row,actual,now_ms)


def _verify_owner_review(row,actual,now_ms):
    import re
    purpose="C11_SAME_ACCOUNT_OWNER_ENROLLMENT_REVIEW_V1"
    fields=frozenset(("source","release_proof_sha","base_image","previous_image","previous_cid",
                      "epoch","account_sha","backup_restore_sha","rollback_image","predecessor_profile_sha"))
    refused="PAPER_OWNER_ENROLLMENT_REVIEW_REFUSED"
    if (type(actual) is not dict or set(actual)!=fields
            or set(row)!=fields|{"purpose","issued_ms","expires_ms"} or row["purpose"]!=purpose
            or any(row[k]!=actual[k] for k in fields)):
        raise PermissionError(refused)
    formats=dict(source=r"[a-f0-9]{40}",epoch=r"[a-f0-9]{32}",
                 release_proof_sha=r"[a-f0-9]{64}",previous_cid=r"[a-f0-9]{64}",
                 predecessor_profile_sha=r"[a-f0-9]{64}",
                 account_sha=r"[a-f0-9]{64}",backup_restore_sha=r"[a-f0-9]{64}",
                 base_image=r"sha256:[a-f0-9]{64}",previous_image=r"sha256:[a-f0-9]{64}",
                 rollback_image=r"sha256:[a-f0-9]{64}")
    if (any(type(row[k]) is not str or re.fullmatch(p,row[k]) is None for k,p in formats.items())
            or row["rollback_image"]!=row["previous_image"] or row["base_image"]==row["previous_image"]
            or any(type(v) is not int for v in (now_ms,row["issued_ms"],row["expires_ms"]))
            or not 0<row["issued_ms"]<=now_ms<row["expires_ms"]<=row["issued_ms"]+300_000):
        raise PermissionError(refused)
    return dict(account_sha=row["account_sha"],review_sha=hashlib.sha256(_canonical(row)).hexdigest(),
                activation_authorized=False)


def _publish_review_once(directory_fd,body,*,owner=0):
    """Create the canonical record exclusively in already pinned root custody.

    This low-level writer does not decide when issuance is authorized.
    """
    import os
    directory=os.fstat(directory_fd)
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=owner
            or stat.S_IMODE(directory.st_mode)!=0o700 or type(body) is not bytes
            or not 1<=len(body)<=4096):
        raise PermissionError("PAPER_OWNER_ENROLLMENT_CUSTODY_REFUSED")
    name="operational-enrollment-review.json"
    # Partial output is invalid and never overwritten or treated as authority.
    fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
               0o400,dir_fd=directory_fd)
    try:
        if os.write(fd,body)!=len(body):
            raise OSError("PAPER_OWNER_ENROLLMENT_WRITE_REFUSED")
        os.fsync(fd)
        os.fsync(directory_fd)
    finally:os.close(fd)


def issue_review_from_stopped_owner(*, review_directory_fd, policy_directory_fd, observed, now_ms):
    return _issue_record(review_directory_fd=review_directory_fd,
                         policy_directory_fd=policy_directory_fd,observed=observed,now_ms=now_ms,_owner=0)


def _issue_record(*, review_directory_fd, policy_directory_fd, observed, now_ms, _owner):
    """Cutover review issuance; only callable inside a trusted stopped fence.

    The separate release/rollback approval must already exist in the owner
    policy mount. The older installed launch entry has no such issuer hook;
    this module does not expose it as a command or mutate runtime state.
    """
    import os
    if os.geteuid()!=_owner:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_OWNER_REFUSED")
    destination=os.fstat(review_directory_fd)
    source=os.fstat(policy_directory_fd)
    if os.path.samestat(destination,source):
        raise PermissionError("PAPER_OWNER_ENROLLMENT_POLICY_ALIAS_REFUSED")
    policy=_read_fixed_owner_record(policy_directory_fd,'approved-operational-release.json',owner=_owner)
    static={"source","release_proof_sha","base_image","previous_image","previous_cid",
            "epoch","account_sha","backup_restore_sha","rollback_image","predecessor_profile_sha"}
    required=static|{"purpose","issued_ms","expires_ms"}
    if (type(observed) is not dict or set(observed)!=static
            or set(policy)!=required or policy["purpose"]!="C11_PROTECTED_OPERATIVE_RELEASE_REVIEW_V1"
            or any(policy[k]!=observed[k] for k in static)
            or any(type(v) is not int for v in (now_ms,policy["issued_ms"],policy["expires_ms"]))
            or not 0<policy["issued_ms"]<=now_ms<policy["expires_ms"]<=policy["issued_ms"]+300_000):
        raise PermissionError("PAPER_OWNER_ENROLLMENT_POLICY_MISMATCH")
    issued=dict(observed,purpose="C11_SAME_ACCOUNT_OWNER_ENROLLMENT_REVIEW_V1",
                issued_ms=now_ms,expires_ms=policy["expires_ms"])
    _verify_owner_review(issued,observed,now_ms)  # reject before creating any record
    _publish_review_once(review_directory_fd,_canonical(issued),owner=_owner)
    return _checked_owner_review(review_directory_fd,actual=observed,now_ms=now_ms,_owner=_owner)
