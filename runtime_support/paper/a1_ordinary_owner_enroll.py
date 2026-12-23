"""One-time protected adoption of guarded ordinary launcher, no account work."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

from . import a1_ordinary_release_selection as change
from .a1_ordinary_owner_install import FENCE, exact_owner_directory, require_no_legacy_launch_entry, small_approval
from .a1_fresh_install_bridge import ROOT
from .a1_supervisor_runtime import _call

PLAN = "ordinary-entry-enrollment-review.json"
PENDING = "ordinary-entry-enrollment-intent.json"
PACKAGE = "ordinary-owner.pyz"
STAGED = "ordinary-owner.staged.pyz"
RETIRED = ".ordinary-retired-launchers"
LEGACY = re.compile(r"a1-fresh-(?:(?:start|prepare)-[A-Za-z0-9_.-]+|supervise)[.]pyz", re.ASCII)


def require(ok):
    change.require(ok)


def _legacy_operation_running():
    flags={b"--prepare-native-epoch",b"--native-supervisor-start",b"--install-ordinary-release"}
    for p in Path("/proc").iterdir():
        if not p.name.isascii() or not p.name.isdecimal() or int(p.name)==os.getpid():
            continue
        try:
            words=(p/"cmdline").read_bytes().split(b"\x00")
        except (FileNotFoundError,ProcessLookupError):
            continue
        if flags.intersection(words) and any(LEGACY.fullmatch(os.fsdecode(a.rsplit(b"/",1)[-1])) for a in words):
            return True
    return False


def _root_program(directory,name,wanted,modes=(0o400,0o444)):
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=directory)
    with os.fdopen(fd,"rb") as file:
        st=os.fstat(file.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and (st.st_uid,st.st_gid)==(0,0)
                and stat.S_IMODE(st.st_mode) in modes and 0<st.st_size<=2*1024*1024)
        require(hashlib.sha256(file.read(2*1024*1024+1)).hexdigest()==wanted
                and change._identity(st)==change._identity(os.fstat(file.fileno()))
                and change._identity(st)==change._identity(os.stat(name,dir_fd=directory,follow_symlinks=False)))
        return change._identity(st)


def legacy_exact(active,archived,wanted):
    """Classify old launch aliases only; archive recovery never resumes an epoch."""
    require(type(wanted) is dict and 0<len(wanted)<=64 and all(
            type(n) is str and LEGACY.fullmatch(n) and change.is_hex(h) for n,h in wanted.items()))
    active_names={n for n in os.listdir(active) if LEGACY.fullmatch(n)}
    stored_names=set(os.listdir(archived))
    require(active_names.isdisjoint(stored_names) and active_names|stored_names==set(wanted))
    for name in sorted(wanted):
        _root_program(active if name in active_names else archived,name,wanted[name])
    return active_names


def enroll(*, resume):
    """Existing root owner provisions exactly one new normal launcher package."""
    require(os.geteuid()==0)
    home=os.open(change.INSTALL,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        exact_owner_directory(home)
        raw,plan=small_approval(home,PLAN)
        require(set(plan)=={"schema","package_sha","installed_sha","running_cid","running_image",
                            "legacy_hashes","recovery_evidence_sha"} and plan["schema"]=="C11_ORDINARY_OWNER_ENTRY_ENROLLMENT_V1"
            and all(change.is_hex(plan[k]) for k in ("package_sha","installed_sha","running_cid","recovery_evidence_sha"))
            and type(plan["running_image"]) is str and plan["running_image"].startswith("sha256:")
            and change.is_hex(plan["running_image"][7:]))
        pending={"schema":"C11_ORDINARY_OWNER_ENTRY_PREPARING_V1","review_sha":change.digest(raw)}
        old,_=change._read(home,change.PROFILE)
        require(change.digest(old)==plan["installed_sha"])
        old_body=json.loads(old)
        require(old_body["worker_image"]==plan["running_image"] and old_body["profile"]["paper_only"] is True)
        evidence,body=small_approval(home,"ordinary-entry-recovery-evidence.json")
        require(change.digest(evidence)==plan["recovery_evidence_sha"]
                and set(body)=={"schema","old_image","old_profile_sha","prestop_restore_sha","old_fresh_proof_sha","activation_authorized"}
                and body["schema"]=="C11_ORDINARY_ENTRY_RECOVERY_REVIEW_V1"
                and body["old_image"]==old_body["worker_image"] and body["old_profile_sha"]==old_body["profile_sha256"]
                and all(change.is_hex(body[k]) for k in ("prestop_restore_sha","old_fresh_proof_sha"))
                and body["activation_authorized"] is False)
        if resume:
            require(small_approval(home,PENDING)[1]==pending and change._named_exists(home,change.LOCK))
        else:
            require(not any(change._named_exists(home,n) for n in (FENCE,PENDING,PACKAGE,change.LOCK)))
            require(Path(sys.argv[0])==change.INSTALL/STAGED)
            _root_program(home,STAGED,plan["package_sha"],(0o444,))
            # Root-owned directory and exclusive creation serialize bootstrap
            # before normal launch packages can recognize an enrolled guard.
            holder=os.open(change.LOCK,os.O_RDONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o400,dir_fd=home)
            try:
                os.fchmod(holder,0o400);os.fsync(holder)
            finally:
                os.close(holder)
            change._write_new(home,PENDING,change.canonical(pending))
            os.fsync(home)
        with change.release_serialization() as (root,check):
            require(change._same(os.fstat(home),os.fstat(root)) and change._read(root,PLAN)[0]==raw
                    and change._read(root,change.PROFILE)[0]==old and small_approval(root,PENDING)[1]==pending)
            current=PACKAGE if change._named_exists(root,PACKAGE) else STAGED
            require(Path(sys.argv[0])==change.INSTALL/current)
            _root_program(root,current,plan["package_sha"],(0o444,))
            if current==PACKAGE:
                require(not change._named_exists(root,STAGED))
            live=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            try:
                exact_owner_directory(live)
                try:
                    os.mkdir(RETIRED,0o700,dir_fd=live)
                    os.fsync(live)
                except FileExistsError:
                    require(resume)
                saved=os.open(RETIRED,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=live)
                try:
                    exact_owner_directory(saved)
                    active=legacy_exact(live,saved,plan["legacy_hashes"])
                    require(not _legacy_operation_running())
                    def observed():
                        item,=json.loads(_call(("inspect","--type","container",plan["running_cid"])))
                        require(item["Id"]==plan["running_cid"] and item["Image"]==plan["running_image"]
                                and item["State"]["Running"] is True and item["State"]["Pid"]>1
                                and item["RestartCount"]==0 and item["HostConfig"]["RestartPolicy"]["Name"]=="no")
                        return item["State"]["Pid"],item["RestartCount"]
                    original=observed()
                    for n in sorted(active):
                        check()
                        id0=_root_program(live,n,plan["legacy_hashes"][n])
                        require(not change._named_exists(saved,n) and not _legacy_operation_running())
                        os.rename(n,n,src_dir_fd=live,dst_dir_fd=saved)
                        os.fsync(saved);os.fsync(live)
                        got=_root_program(saved,n,plan["legacy_hashes"][n])
                        require(got[:2]==id0[:2])
                    require(not legacy_exact(live,saved,plan["legacy_hashes"]))
                    require_no_legacy_launch_entry()
                    require(observed()==original and change._read(root,change.PROFILE)[0]==old)
                    if current==STAGED:
                        require(not change._named_exists(root,PACKAGE))
                        os.rename(STAGED,PACKAGE,src_dir_fd=root,dst_dir_fd=root)
                        os.fsync(root)
                    _root_program(root,PACKAGE,plan["package_sha"],(0o444,))
                    record=change.canonical({"schema":"C11_ORDINARY_EXCLUSIVE_OWNER_ENTRY_V1",
                                            "package_path":str(change.INSTALL/PACKAGE),"package_sha":plan["package_sha"]})
                    try:
                        change._write_new(root,FENCE,record)
                    except FileExistsError:
                        require(resume and change._read(root,FENCE)[0]==record)
                    os.fsync(root)
                    check()
                    require(change._read(root,FENCE)[0]==record and observed()==original)
                    # Preserve immutable intent as audit after the enrolled
                    # record is durable. It never grants a launch or profile swap.
                    return dict(legacy_archived=len(plan["legacy_hashes"]),incumbent_unchanged=True,
                                activation_authorized=False)
                finally:
                    os.close(saved)
            finally:
                os.close(live)
    finally:
        os.close(home)


def main(argv):
    try:
        require(argv in ([],["--resume"]))
        print(json.dumps(enroll(resume=bool(argv)),sort_keys=True))
        return 0
    except (OSError,RuntimeError,ValueError,TypeError,KeyError):
        print(change.DENIED,file=sys.stderr)
        return 2
