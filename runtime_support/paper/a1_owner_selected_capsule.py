"""Publish exactly the independently attested selected-Worker capsule.

The existing root maintenance controller owns the canonical reservation OFD.
This component has no launch, backend command, signer or permission interface.
It reads fixed previously authenticated custody; it never mints approval.
"""
from hashlib import sha256
import json
import os
import time
from pathlib import Path
import re
import stat

from .a1_owner_enrollment_plan import _read_fixed_owner_record, _canonical
from .a1_owner_daemon_inventory import installed_snapshot

DENIED='PAPER_OWNER_SELECTED_CAPSULE_REFUSED'
RESERVATION='account-transition.lock'
HOLD='account-transition.hold'
FILE='operational-selected.{}.json'
HEX=re.compile(r'[a-f0-9]{64}')


def require(value):
    if not value:
        raise PermissionError(DENIED)


def _same_physical_owner_lease(control, reservation):
    """Verify the controller's exact OFD, not merely contention by someone."""
    root=os.fstat(control)
    handle=os.fstat(reservation)
    require(stat.S_ISDIR(root.st_mode) and root.st_uid==0 and root.st_gid==2000
            and stat.S_IMODE(root.st_mode)==0o750
            and stat.S_ISREG(handle.st_mode) and handle.st_uid==0 and handle.st_gid==2000
            and stat.S_IMODE(handle.st_mode)==0o440 and handle.st_nlink==1 and handle.st_size==0
            and os.path.samestat(handle,os.stat(RESERVATION,dir_fd=control,follow_symlinks=False)))
    rows=[x.split() for x in Path(f'/proc/self/fdinfo/{reservation}').read_text().splitlines()
          if x.startswith('lock:')]
    require(len(rows)==1 and len(rows[0])==9)
    row=rows[0]
    require(re.fullmatch(r'[0-9]+:',row[1]) and row[2:5]==['FLOCK','ADVISORY','WRITE']
            and row[5]==str(os.getpid()) and row[7:]==['0','EOF'])
    m=re.fullmatch(r'([a-fA-F0-9]+):([a-fA-F0-9]+):([0-9]+)',row[6])
    require(m is not None and (int(m[1],16),int(m[2],16),int(m[3]))==
            (os.major(handle.st_dev),os.minor(handle.st_dev),handle.st_ino))
    return [root.st_dev,root.st_ino],[handle.st_dev,handle.st_ino]


def _readonly_capsule(review, sha):
    fd=os.open('verified-operational-capsule.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,
               dir_fd=review)
    try:
        a=os.fstat(fd)
        require(stat.S_ISREG(a.st_mode) and a.st_uid==0 and a.st_nlink==1
                and stat.S_IMODE(a.st_mode)==0o400 and 0<a.st_size<=19000)
        raw=os.pread(fd,19001,0)
        b=os.fstat(fd)
        require(a.st_size==len(raw) and (a.st_size,a.st_mtime_ns,a.st_ctime_ns)==(b.st_size,b.st_mtime_ns,b.st_ctime_ns)
                and os.path.samestat(a,os.stat('verified-operational-capsule.json',dir_fd=review,follow_symlinks=False))
                and sha256(raw).hexdigest()==sha)
        return raw
    finally:
        os.close(fd)



def _check_capsule_payload(raw, policy, now_ms):
    outer=json.loads(raw)
    require(type(outer) is dict and set(outer)=={'grant','signature','boot','boot_signature'}
            and _canonical(outer)==raw
            and all(type(x) is str and re.fullmatch(r'(?:[a-f0-9]{2})+',x) for x in outer.values()))
    grant_raw,boot_raw=(bytes.fromhex(outer[k]) for k in ('grant','boot'))
    grant,boot=json.loads(grant_raw),json.loads(boot_raw)
    require(type(grant) is dict and type(boot) is dict and _canonical(grant)==grant_raw
            and _canonical(boot)==boot_raw and sha256(grant_raw).hexdigest()==policy['grant_sha']
            and grant.get('schema')=='C11_OPERATIONAL_SAME_ACCOUNT_SELECTED_V1'
            and boot.get('schema')=='C11_OPERATIONAL_SAME_ACCOUNT_OWNER_BOOT_V1'
            and boot.get('grant_sha')==policy['grant_sha']
            and type(grant.get('issued_ms')) is int and type(grant.get('expires_ms')) is int
            and grant['issued_ms']<=now_ms<grant['expires_ms']<=grant['issued_ms']+120000)
    for field in ('epoch','role','control','reservation','cid','image','prior_cid','old_image','backup_sha','bootproof_sha'):
        require(grant.get(field)==policy[field] and (field=='reservation' or boot.get(field)==policy[field]))


def _create_exact(directory, name, bytes_):
    fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o440,dir_fd=directory)
    try:
        os.fchown(fd,0,2000)
        os.fchmod(fd,0o440)
        require(os.write(fd,bytes_)==len(bytes_))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.fsync(directory)


def publish_selected_capsule(*, review_fd, control_fd, reservation_fd, verified_cutover):
    """Root-only last step before starting the selected stopped instance.

    verified_cutover is the independently observed *same transaction* custody
    recheck, not booleans from the CLI, capsule, environment or sudo options.
    The caller retains the same EX OFD through native readiness ACK. There is
    no retry or cleanup on uncertain writes; preserve prior capsule bytes.
    """
    require(os.geteuid()==0)
    control,reservation=_same_physical_owner_lease(control_fd,reservation_fd)
    policy=_read_fixed_owner_record(review_fd,'verified-operational-capsule-readback.json')
    required={'schema','epoch','role','control','reservation','capsule_sha','grant_sha',
              'cid','image','prior_cid','old_image','backup_sha','bootproof_sha','daemon_identities','census_sha'}
    require(set(policy)==required and policy['schema']=='C11_OWNER_SELECTED_VERIFIED_CAPSULE_V1'
            and policy['role'] in ('candidate','rollback') and policy['control']==control
            and policy['reservation']==reservation
            and type(policy['epoch']) is str and re.fullmatch(r'[a-f0-9]{32}',policy['epoch'])
            and all(type(policy[k]) is str and HEX.fullmatch(policy[k]) for k in
                    ('capsule_sha','grant_sha','cid','image','prior_cid','old_image','backup_sha','bootproof_sha','census_sha')))
    actual_keys=required-{'schema','capsule_sha','grant_sha','daemon_identities'}
    require(type(verified_cutover) is dict and set(verified_cutover)==actual_keys
            and all(verified_cutover[k]==policy[k] for k in actual_keys))
    saved=policy['daemon_identities']
    require(type(saved) is dict and all(type(k) is str and re.fullmatch('[1-9][0-9]{0,9}',k)
                                      and type(v) is list for k,v in saved.items()))
    pins={int(k):tuple(v) for k,v in saved.items()}
    def recheck():
        require(_same_physical_owner_lease(control_fd,reservation_fd)==(control,reservation))
        # Root's externally reviewed census also checks effective ancestry
        # and continuously enforced mutation scope. Docker readback alone
        # is never accepted as a universal writer fence.
        actual=installed_snapshot(pins)
        require(sha256(_canonical(actual)).hexdigest()==policy['census_sha'])
    recheck()
    blob=_readonly_capsule(review_fd,policy['capsule_sha'])
    _check_capsule_payload(blob,policy,time.time_ns()//1_000_000)
    # Retain the immutable capsule by content; activate only its digest
    # pointer after repeated owner/census proof. A prior HOLD never overwritten.
    name=FILE.format(policy['grant_sha'])
    _create_exact(control_fd,name,blob)
    recheck()
    _create_exact(control_fd,HOLD,(policy['grant_sha']+'\n').encode())
    recheck()
    return policy['grant_sha']
