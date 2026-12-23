"""One-time protected adoption of guarded ordinary launcher, no account work."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from . import a1_ordinary_release_selection as change
from .a1_ordinary_owner_install import (FENCE, ENTRY_PENDING, ENTRY_COMMITTED, entry_terminal_body,
    exact_owner_directory, require_no_legacy_launch_entry, require_terminal_entry, small_approval)
from .a1_fresh_install_bridge import ROOT
from .a1_supervisor_runtime import _call

PLAN = "ordinary-entry-enrollment-review.json"
PENDING = ENTRY_PENDING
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


SYSTEMD_UNIT = re.compile(r"[A-Za-z0-9_@.-]*(?:c11|freqtrade|oi20|paper)[A-Za-z0-9_@.-]*[.](?:service|timer)",re.ASCII)
UNIT_FILES=("list-unit-files","--type=service","--type=timer","--no-legend","--no-pager")
LIVE_UNITS=("list-units","--all","--type=service","--type=timer","--plain","--no-legend","--no-pager")
UNIT_SHOW=("show","--no-pager","--property=Id,UnitFileState,ActiveState,Triggers,ExecStart,ExecStartPre,ExecStartPost,ExecCondition")


def host_scheduler_identity():
    """Fixed initial-host systemd, never use the private daemon /run for systemd."""
    p=Path("/proc/1")
    executable=(p/"exe").stat()
    intended=(p/"root/usr/lib/systemd/systemd").stat()
    mount=(p/"ns/mnt").stat()
    ours=Path("/proc/self/ns/mnt").stat()
    require(_same_exec(executable,intended) and stat.S_ISREG(executable.st_mode)
            and executable.st_uid==0 and not executable.st_mode&0o022
            and (p/"comm").read_text().strip()=="systemd" and not os.path.samestat(mount,ours))
    uids=[line.split()[1:] for line in (p/"status").read_text().splitlines() if line.startswith("Uid:")]
    require(uids==[["0","0","0","0"]])
    header,tail=(p/"stat").read_text().rsplit(") ",1)
    ticks=int(tail.split()[19])
    boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    require(header=="1 (systemd" and ticks>=0 and
            re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",boot))
    require(os.path.samestat(mount,(p/"ns/mnt").stat()) and _same_exec(executable,(p/"exe").stat()))
    return (boot,ticks,mount.st_dev,mount.st_ino,executable.st_dev,executable.st_ino)


def _same_exec(a,b):
    return change._identity(a)==change._identity(b)


def scheduler_query(args,host):
    require(type(args) is tuple and (args in (UNIT_FILES,LIVE_UNITS) or
            len(args)==4 and args[:3]==UNIT_SHOW and type(args[3]) is str and SYSTEMD_UNIT.fullmatch(args[3].lower())))
    require(host_scheduler_identity()==host)
    out=subprocess.run(("/usr/bin/nsenter","--mount=/proc/1/ns/mnt","--","/usr/bin/systemctl",*args),
                       capture_output=True,check=True,timeout=7,
                       env={"PATH":"/usr/bin:/bin","LANG":"C"}).stdout
    require(len(out)<=1024*1024 and host_scheduler_identity()==host)
    return out


def legacy_scheduler_snapshot():
    """Read fixed host systemd/cron surfaces without running or changing services.

    The root-bound review must identify the complete eligible owner launch
    surface. This verifies concrete host systemd/cron and running legacy
    operations, not arbitrary root-owned programs. The Docker owner path
    stays in its already isolated private daemon mount namespace.
    """
    host=host_scheduler_identity()
    flags=(b"--native-supervisor-start",b"--prepare-native-epoch")
    sources=(scheduler_query(UNIT_FILES,host),scheduler_query(LIVE_UNITS,host))
    state={}
    names=set()
    for inventory,src in enumerate(sources):
        for line in src.decode("utf-8").splitlines():
            fields=line.split()
            if not fields or not SYSTEMD_UNIT.fullmatch(fields[0].lower()):
                continue
            if fields[0].endswith(("@.service","@.timer")):
                # systemctl show rejects uninstantiated templates. A disabled
                # or masked template is not an invocation; its instantiated
                # units are still collected and checked through actual show.
                require(inventory==0 and len(fields)>=2 and fields[1] in ("disabled","masked"))
                state[fields[0]]=change.digest(line.encode())
            else:
                names.add(fields[0])
    require(len(names)+len(state)<=64)
    for name in sorted(names):
        body=scheduler_query((*UNIT_SHOW,name),host)
        require(not (b"ExecStart" in body and any(x in body for x in flags)))
        state[name]=change.digest(body)
    cronroot=Path("/proc/1/root/etc")
    crons=[cronroot/"crontab"]
    sibling=cronroot/"cron.d"
    if sibling.is_dir():
        crons+=sorted(sibling.iterdir())
    require(len(crons)<=128)
    for p in crons:
        try:
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
        except FileNotFoundError:
            continue
        with os.fdopen(fd,"rb") as handle:
            st=os.fstat(handle.fileno())
            require(stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_nlink==1 and 0<=st.st_size<=65536)
            raw=handle.read(65537)
            require(len(raw)==st.st_size and change._identity(st)==change._identity(p.lstat())
                    and not any(x in raw for x in flags))
            state[str(p.relative_to(cronroot))]=change.digest(raw)
    require(host_scheduler_identity()==host and not _legacy_operation_running())
    return change.digest(change.canonical(state))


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


def legacy_exact(active,archived,wanted,original=None):
    """Classify old launch aliases only; archive recovery never resumes an epoch."""
    require(type(wanted) is dict and 0<len(wanted)<=64 and all(
            type(n) is str and LEGACY.fullmatch(n) and change.is_hex(h) for n,h in wanted.items()))
    active_names={n for n in os.listdir(active) if LEGACY.fullmatch(n)}
    stored_names=set(os.listdir(archived))
    require(active_names.isdisjoint(stored_names) and active_names|stored_names==set(wanted))
    if original is not None:
        require(type(original) is dict and set(original)==set(wanted))
    for name in sorted(wanted):
        identity=_root_program(active if name in active_names else archived,name,wanted[name])
        if original is not None:
            require(type(original[name]) is list and len(original[name])==2
                    and all(type(x) is int and x>0 for x in original[name])
                    and list(identity[:2])==original[name])
    return active_names


def incumbent_observation(plan):
    def inspect():
        item,=json.loads(_call(("inspect","--type","container",plan["running_cid"])))
        require(item["Id"]==plan["running_cid"] and item["Image"]==plan["running_image"]
                and item["State"]["Running"] is True and type(item["State"]["Pid"]) is int
                and item["State"]["Pid"]>1 and item["RestartCount"]==0
                and item["HostConfig"]["RestartPolicy"]["Name"]=="no")
        return item["State"]["Pid"]
    pid=inspect()
    p=Path("/proc")/str(pid)/"stat"
    def started():
        fields=p.read_text().rsplit(") ",1)
        require(len(fields)==2 and fields[0].split(" ",1)[0]==str(pid))
        ticks=int(fields[1].split()[19])
        require(ticks>0)
        return ticks
    ticks=started()
    require(inspect()==pid and started()==ticks)
    return [pid,ticks]


def check_resume_custody(record, review_sha, observed, active, archived, wanted):
    require(type(record) is dict and set(record)=={"schema","review_sha","incumbent","original_aliases"}
            and record["schema"]=="C11_ORDINARY_OWNER_ENTRY_PREPARING_V1"
            and record["review_sha"]==review_sha and record["incumbent"]==observed
            and type(record["incumbent"]) is list and len(record["incumbent"])==2
            and all(type(x) is int and x>0 for x in record["incumbent"]))
    return legacy_exact(active,archived,wanted,record["original_aliases"])


def finalize_entry(root, pending, record, *, resume, verify_final):
    try:
        change._write_new(root,FENCE,record)
    except FileExistsError:
        require(resume and change._read(root,FENCE)[0]==record)
    os.fsync(root)
    require(verify_final() is None)
    fence=change._read(root,FENCE)
    intent=change._read(root,PENDING)
    require(fence[0]==record and intent[0]==change.canonical(pending))
    terminal=change.canonical(entry_terminal_body(intent,fence))
    try:
        change._write_new(root,ENTRY_COMMITTED,terminal)
    except FileExistsError:
        require(resume and change._read(root,ENTRY_COMMITTED)[0]==terminal)
    require(require_terminal_entry(root)==record)


def enroll(*, resume):
    """Existing root owner provisions exactly one new normal launcher package."""
    require(os.geteuid()==0)
    home=os.open(change.INSTALL,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        exact_owner_directory(home)
        raw,plan=small_approval(home,PLAN)
        require(set(plan)=={"schema","package_sha","installed_sha","running_cid","running_image",
                            "legacy_hashes","recovery_evidence_sha","legacy_scheduler_sha"} and plan["schema"]=="C11_ORDINARY_OWNER_ENTRY_ENROLLMENT_V1"
            and all(change.is_hex(plan[k]) for k in ("package_sha","installed_sha","running_cid","recovery_evidence_sha","legacy_scheduler_sha"))
            and type(plan["running_image"]) is str and plan["running_image"].startswith("sha256:")
            and change.is_hex(plan["running_image"][7:]))
        review_sha=change.digest(raw)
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
        require(legacy_scheduler_snapshot()==plan["legacy_scheduler_sha"])
        if resume:
            pending=small_approval(home,PENDING)[1]
            require(change._named_exists(home,change.LOCK))
        else:
            require(not any(change._named_exists(home,n) for n in (FENCE,PENDING,ENTRY_COMMITTED,PACKAGE,change.LOCK)))
            require(Path(sys.argv[0])==change.INSTALL/STAGED)
            _root_program(home,STAGED,plan["package_sha"],(0o444,))
            live=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            try:
                exact_owner_directory(live)
                wanted=plan["legacy_hashes"]
                require(type(wanted) is dict and 0<len(wanted)<=64 and all(
                        type(n) is str and LEGACY.fullmatch(n) and change.is_hex(h) for n,h in wanted.items()))
                active={n for n in os.listdir(live) if LEGACY.fullmatch(n)}
                require(active==set(wanted) and not change._named_exists(live,RETIRED)
                        and not _legacy_operation_running())
                original_aliases={n:list(_root_program(live,n,wanted[n])[:2]) for n in sorted(active)}
                pending=dict(schema="C11_ORDINARY_OWNER_ENTRY_PREPARING_V1",review_sha=review_sha,
                             incumbent=incumbent_observation(plan),original_aliases=original_aliases)
            finally:
                os.close(live)
            # Exact original process and physical aliases must be durable
            # before the first rename. Crash before PENDING safely refuses.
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
            original=incumbent_observation(plan)
            require(pending.get("review_sha")==review_sha and pending.get("incumbent")==original
                    and legacy_scheduler_snapshot()==plan["legacy_scheduler_sha"])
            live=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            try:
                exact_owner_directory(live)
                if not change._named_exists(live,RETIRED):
                    wanted=plan["legacy_hashes"]
                    require({n for n in os.listdir(live) if LEGACY.fullmatch(n)}==set(wanted)
                            and {n:list(_root_program(live,n,wanted[n])[:2]) for n in wanted}==pending["original_aliases"])
                    os.mkdir(RETIRED,0o700,dir_fd=live)
                    os.fsync(live)
                else:
                    require(resume)
                saved=os.open(RETIRED,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=live)
                try:
                    exact_owner_directory(saved)
                    active=check_resume_custody(pending,review_sha,original,live,saved,plan["legacy_hashes"])
                    require(not _legacy_operation_running())
                    for n in sorted(active):
                        check()
                        id0=_root_program(live,n,plan["legacy_hashes"][n])
                        require(list(id0[:2])==pending["original_aliases"][n]
                                and not change._named_exists(saved,n) and not _legacy_operation_running()
                                and incumbent_observation(plan)==original)
                        os.rename(n,n,src_dir_fd=live,dst_dir_fd=saved)
                        os.fsync(saved);os.fsync(live)
                        got=_root_program(saved,n,plan["legacy_hashes"][n])
                        require(got[:2]==id0[:2])
                    require(not check_resume_custody(
                        pending,review_sha,incumbent_observation(plan),live,saved,plan["legacy_hashes"]))
                    require_no_legacy_launch_entry()
                    require(legacy_scheduler_snapshot()==plan["legacy_scheduler_sha"])
                    require(incumbent_observation(plan)==original and change._read(root,change.PROFILE)[0]==old)
                    if current==STAGED:
                        require(not change._named_exists(root,PACKAGE))
                        os.rename(STAGED,PACKAGE,src_dir_fd=root,dst_dir_fd=root)
                        os.fsync(root)
                    _root_program(root,PACKAGE,plan["package_sha"],(0o444,))
                    record=change.canonical({"schema":"C11_ORDINARY_EXCLUSIVE_OWNER_ENTRY_V1",
                                            "package_path":str(change.INSTALL/PACKAGE),"package_sha":plan["package_sha"]})
                    def verify_final():
                        check()
                        require(incumbent_observation(plan)==original
                                and not check_resume_custody(pending,review_sha,original,live,saved,plan["legacy_hashes"])
                                and legacy_scheduler_snapshot()==plan["legacy_scheduler_sha"]
                                and change._read(root,change.PROFILE)[0]==old)
                    finalize_entry(root,pending,record,resume=resume,verify_final=verify_final)
                    # The fixed pending and terminal receipts remain immutable
                    # audit; no future ordinary upgrade repeats enrollment.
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
    except (OSError,RuntimeError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        print(change.DENIED,file=sys.stderr)
        return 2
