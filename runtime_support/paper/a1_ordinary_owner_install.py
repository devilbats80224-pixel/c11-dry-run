"""Fixed installed-owner entry for an ordinary fresh release selection, never start."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
from contextlib import ExitStack
import fcntl

from . import a1_ordinary_release_selection as change

POLICY = "ordinary-release-review.json"
NEXT = "ordinary-next-installed.json"
FENCE = "ordinary-active-entry.json"
ENTRY_PENDING = "ordinary-entry-enrollment-intent.json"
ENTRY_COMMITTED = "ordinary-entry-enrollment-committed.json"
ARCHIVES = "ordinary-retirement"
HEX32 = re.compile(r"[0-9a-f]{32}", re.ASCII)
EPOCHS = Path("/data/trading/c11-supervisor-fresh/epochs")
NAMES = {
    "causal-candles.sqlite", "observer-native-owned-v1.sqlite", "trades.c11.paper.sqlite",
    "hard-stop.sqlite", "docker-observer.sqlite", "intents.sqlite", "paper-evidence.sqlite",
    "c11-native-owned-startup-status.json", "c11-supervisor-fresh.consumed", "c11-paper.writer.lock",
}
SIDECARS = {"trades.c11.paper.sqlite-wal", "trades.c11.paper.sqlite-shm"}
PLAN = {
    "schema", "epoch", "old_cid", "old_installed_sha", "next_installed_sha", "old_fallback_sha",
    "final_archive_sha", "external_restore_sha", "daemon_pins", "owner_daemon", "entry_custody_sha", "backup_device_uuid",
    "public_disjoint_sha",
}


def require(ok):
    change.require(ok)


def opened_directory(name, cleanup, *, relative=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=relative)
    cleanup.callback(os.close, fd)
    return fd


def exact_owner_directory(fd):
    st = os.fstat(fd)
    require((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) == (0, 0, 0o700))


def small_approval(fd, name):
    raw, _ = change._read(fd, name)
    body = json.loads(raw)
    require(type(body) is dict and change.canonical(body) == raw)
    return raw, body


def entry_terminal_body(pending, fence):
    return dict(schema="C11_ORDINARY_OWNER_ENTRY_COMMITTED_V1",
                pending_sha=change.digest(pending[0]), pending_inode=list(pending[1][:2]),
                fence_sha=change.digest(fence[0]), fence_inode=list(fence[1][:2]))


def require_terminal_entry(install_fd):
    pending=change._read(install_fd,ENTRY_PENDING)
    fence=change._read(install_fd,FENCE)
    terminal=change._read(install_fd,ENTRY_COMMITTED)
    require(terminal[0]==change.canonical(entry_terminal_body(pending,fence)))
    # The enrollment writer may have exposed its terminal name but been
    # interrupted on the final directory sync. No use before re-certifying it.
    os.fsync(install_fd)
    for name, observed in ((ENTRY_PENDING,pending),(FENCE,fence),(ENTRY_COMMITTED,terminal)):
        require(change._read(install_fd,name)==observed)
    return fence[0]


def instance_record(install_fd, expected_sha=None):
    raw=require_terminal_entry(install_fd)
    row=json.loads(raw)
    require((expected_sha is None or change.digest(raw) == expected_sha)
            and type(row) is dict and change.canonical(row)==raw
            and set(row) == {"schema", "package_path", "package_sha"})
    require(row["schema"] == "C11_ORDINARY_EXCLUSIVE_OWNER_ENTRY_V1" and change.is_hex(row["package_sha"]))
    # Operational launchers are installed only at the fixed root control path.
    # The release review must separately prove no existing legacy launch alias
    # remains eligible. This check does not purport to constrain arbitrary root.
    expected = change.INSTALL / "ordinary-owner.pyz"
    require(row["package_path"] == str(expected) and Path(sys.argv[0]) == expected)
    from .a1_ordinary_owner_migration import effective_package
    package_sha, policy = effective_package(install_fd,raw)
    fd = os.open(expected, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as file:
        s = os.fstat(file.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and (s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode))
                == (0, 0, 0o444) and 0 < s.st_size <= 2 * 1024 * 1024)
        require(change.digest(file.read(2 * 1024 * 1024 + 1)) == package_sha
                and change._identity(s) == change._identity(expected.lstat()))
    return policy


def require_no_legacy_launch_entry():
    """Registered versioned native launch aliases must have been retired.

    Do not uninstall/move them here. Immutable archived packages remain
    available as evidence; old strategy fallback uses the guarded package
    with the prior approved immutable worker image.
    """
    from .a1_fresh_install_bridge import ROOT
    st = ROOT.lstat()
    require(stat.S_ISDIR(st.st_mode) and (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) == (0, 0, 0o700))
    for item in ROOT.iterdir():
        require(not (item.name == "a1-fresh-supervise.pyz"
                     or re.fullmatch(r"a1-fresh-(?:start|prepare)-[A-Za-z0-9_.-]+[.]pyz", item.name)))
    for item in Path("/proc").iterdir():
        if not item.name.isascii() or not item.name.isdecimal() or int(item.name) == os.getpid():
            continue
        try:
            args = (item / "cmdline").read_bytes().split(b"\x00")
        except (FileNotFoundError, ProcessLookupError):
            continue
        launch = {b"--prepare-native-epoch", b"--native-supervisor-start", b"--install-ordinary-release"}
        require(not launch.intersection(args) or not any(b"/a1-fresh-" in arg and arg.endswith(b".pyz") for arg in args))


def _file_digest(stream, upper=2**31):
    sha = hashlib.sha256()
    length = 0
    for blob in iter(lambda: stream.read(1024 * 1024), b""):
        length += len(blob)
        require(length <= upper)
        sha.update(blob)
    return sha.hexdigest(), length


def verify_quiescent_archive(state_fd, archive_fd, approval):
    """Exact entire stopped epoch, preserving the immutable native consumed marker."""
    listing = set(os.listdir(state_fd))
    require(listing in (NAMES, NAMES | SIDECARS))
    fd = os.open("old-final.tar", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=archive_fd)
    verified = {}
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        require(stat.S_ISREG(st.st_mode) and (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode), st.st_nlink)
                == (0, 0, 0o400, 1))
        require(_file_digest(stream)[0] == approval["final_archive_sha"])
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:") as archive:
            nodes = archive.getmembers()
            require(len(nodes) == len(listing) and {node.name for node in nodes} == listing)
            for node in nodes:
                require(node.isreg() and 0 <= node.size <= 2**30)
                item = os.open(node.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=state_fd)
                with os.fdopen(item, "rb") as native, archive.extractfile(node) as copied:
                    s = os.fstat(native.fileno())
                    require(stat.S_ISREG(s.st_mode) and (s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode), s.st_nlink)
                            == (1000, 2000, 0o600, 1))
                    recovered, length = _file_digest(native)
                    require((recovered, length) == _file_digest(copied)
                            and length == node.size == s.st_size
                            and change._identity(s) == change._identity(os.stat(
                                node.name, dir_fd=state_fd, follow_symlinks=False)))
                    verified[node.name] = recovered
        require(change._identity(st) == change._identity(os.stat("old-final.tar", dir_fd=archive_fd, follow_symlinks=False)))
    require(set(os.listdir(state_fd)) == listing)
    raw, external = small_approval(archive_fd, "independent-final-restore.json")
    require(change.digest(raw) == approval["external_restore_sha"]
            and set(external) == {"schema", "epoch", "archive_sha", "files", "device_uuid", "database_count", "held",
                                  "active_slots", "pending", "orders", "precommit", "unconfirmed_exit"}
            and external["schema"] == "C11_ORDINARY_OWNER_INDEPENDENT_FINAL_RESTORE_V1"
            and external["epoch"] == approval["epoch"] and external["archive_sha"] == approval["final_archive_sha"]
            and external["files"] == verified and type(external["device_uuid"]) is str
            and external["device_uuid"] == approval["backup_device_uuid"]
            and re.fullmatch(r"[A-F0-9]{8}(?:-[A-F0-9]{4}){3}-[A-F0-9]{12}", external["device_uuid"])
            and type(external["database_count"]) is int and external["database_count"] == 7
            and all(type(external[k]) is int for k in ("held", "active_slots", "pending", "orders", "precommit", "unconfirmed_exit"))
            and external["held"] == external["active_slots"] and external["held"] >= 0
            and all(external[k] == 0 for k in ("pending", "orders", "precommit", "unconfirmed_exit")))
    return external["held"]


def select(*, recover=False):
    """No CLI identities/paths, root review and current independent sources only."""
    from .a1_owner_daemon_inventory import (
                                           _path_components, check_retired_ordinary_scope)
    from .a1_supervisor_runtime import _call
    from .a1_ordinary_docker_access import (disjoint_public_paper_digest,ordinary_snapshot,
                                             require_ordinary_daemon,require_private_paper_custody)
    from .a1_independent_restore_review import _source_read

    with change.release_serialization() as (root, lease), ExitStack() as close:
        receipt, plan = small_approval(root, POLICY)
        require(set(plan) == PLAN and plan["schema"] == "C11_ORDINARY_OWNER_RELEASE_REVIEW_V1"
                and type(plan["epoch"]) is str and HEX32.fullmatch(plan["epoch"])
                and all(change.is_hex(plan[k]) for k in ("old_cid", "old_installed_sha", "next_installed_sha",
                        "old_fallback_sha", "final_archive_sha", "external_restore_sha", "entry_custody_sha", "public_disjoint_sha")))
        current, identity = change._read(root, change.PROFILE)
        proposed, _ = change._read(root, NEXT)
        if recover:
            interrupted = change._journal(root)
            require(interrupted is not None and interrupted["phase"] == "INTENT"
                    and interrupted["old_sha"] == plan["old_installed_sha"]
                    and interrupted["new_sha"] == plan["next_installed_sha"])
            prior, _ = change._read(root, "installed.before." + interrupted["old_sha"] + ".json")
        else:
            prior = current
        require(change.digest(prior) == plan["old_installed_sha"] and change.digest(proposed) == plan["next_installed_sha"])
        old, new = change.profile_transition(prior, proposed)
        instance_record(root, plan["entry_custody_sha"])
        require_no_legacy_launch_entry()
        require(type(plan["daemon_pins"]) is dict and all(type(k) is str and k.isascii() and k.isdigit()
                and str(int(k)) == k and type(v) is list for k, v in plan["daemon_pins"].items())
                and type(plan["owner_daemon"]) is int)
        pins = {int(k): tuple(v) for k, v in plan["daemon_pins"].items()}
        require(plan["owner_daemon"] in pins)
        archives = opened_directory(ARCHIVES, close, relative=root)
        exact_owner_directory(archives)
        archive = opened_directory(plan["epoch"], close, relative=archives)
        exact_owner_directory(archive)
        fallback_raw, fallback = small_approval(archive, "old-fresh-fallback.json")
        require(change.digest(fallback_raw) == plan["old_fallback_sha"]
                and fallback == {"schema": "C11_ORDINARY_VERIFIED_OLD_FRESH_FALLBACK_V1",
                                 "image": old["worker_image"], "profile_sha256": old["profile_sha256"],
                                 "reuse_old_account": False, "verified": True})
        parents = opened_directory(EPOCHS, close)
        exact_owner_directory(parents)
        epoch = opened_directory(plan["epoch"], close, relative=parents)
        exact_owner_directory(epoch)
        state = opened_directory("state", close, relative=epoch)
        ident = os.fstat(state)
        require((ident.st_uid, ident.st_gid, stat.S_IMODE(ident.st_mode)) == (1000, 2000, 0o700))
        writer = os.open("c11-paper.writer.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=state)
        close.callback(os.close, writer)
        lock = os.fstat(writer)
        require(stat.S_ISREG(lock.st_mode) and (lock.st_uid, lock.st_gid, stat.S_IMODE(lock.st_mode), lock.st_nlink)
                == (1000, 2000, 0o600, 1))
        fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state_path = EPOCHS / plan["epoch"] / "state"

        def reobserve():
            lease()
            require(change._read(root, POLICY)[0] == receipt
                    and change._same(ident, state_path.lstat())
                    and change._same(lock, os.stat("c11-paper.writer.lock", dir_fd=state, follow_symlinks=False)))
            access = instance_record(root, plan["entry_custody_sha"])
            require_no_legacy_launch_entry()
            daemon = plan["owner_daemon"]
            require_ordinary_daemon(daemon, pins[daemon], access)
            r, = json.loads(_call(("inspect", "--type", "container", plan["old_cid"])))
            require(r["Id"] == plan["old_cid"] and r["Image"] == old["worker_image"] and r["State"]["Running"] is False
                    and r["State"]["Status"] == "exited" and r["State"]["Pid"] == 0
                    and r["HostConfig"]["RestartPolicy"]["Name"] == "no" and r["Config"]["User"] == "1000:2000")
            account, = [m for m in r["Mounts"] if m["Destination"] == "/c11-paper"]
            require(account["Type"] == "volume" and account["RW"] is True)
            roots = {p: Path("/proc") / str(p) / "root" for p in pins}
            chain = _path_components(roots[daemon], str(state_path))
            require(chain[-1] == (ident.st_dev, ident.st_ino))
            st = ordinary_snapshot(pins,daemon)
            check_retired_ordinary_scope(st, namespace_roots=roots, state_ancestor_chain=chain,
                    protected={chain[-1]}, scoped_daemon=daemon, scoped_volume=account["Name"], predecessor=r["Id"])
            require_private_paper_custody(st,daemon)
            require(disjoint_public_paper_digest(st,owner=daemon,namespace_roots=roots,state_chain=chain)
                    ==plan["public_disjoint_sha"])
            config, = json.loads(_call(("image", "inspect", new["worker_image"])))
            require(config["Id"] == new["worker_image"] and config["Architecture"] == "arm64" and config["Os"] == "linux"
                    and config["Config"]["User"] == "1000:2000" and config["Config"]["Entrypoint"] ==
                    ["python", "-B", "/opt/c11_owned_modules/release_stage.py"]
                    and config["Config"].get("Cmd") in (None, [])
                    and type(config["Config"].get("Env")) is list
                    and change.digest(json.dumps(config["Config"]["Env"], separators=(",", ":")).encode())
                    == new["environment_sha256"]
                    and not any(config["Config"].get(k) for k in ("Volumes", "ExposedPorts", "Healthcheck")))
            # Existing physical owner VFS store. No container start or reprobe at commit.
            source = config["GraphDriver"]["Data"]["SourceDir"]
            require(config["GraphDriver"]["Name"] == "vfs"
                    and type(source) is str and re.fullmatch(r"/data/trading/c11-supervisor-fresh/engine-data/vfs/dir/[a-f0-9]{64}", source))
            stage = roots[daemon] / source.lstrip("/") / "opt/c11_owned_modules"
            sfd = opened_directory(stage, close)
            raw, _ = change._read(sfd, "paper_supervisor_install.json")
            require(raw == change.canonical(new["profile"]))
            startup, _ = change._read(sfd, "stage_pin.py")
            import ast
            specs = ast.parse(startup).body
            keys = {}
            for row in specs:
                require(isinstance(row, ast.Assign) and len(row.targets) == 1
                        and isinstance(row.targets[0], ast.Name) and row.targets[0].id not in keys)
                keys[row.targets[0].id] = ast.literal_eval(row.value)
            require(keys.get("SUPERVISOR_TRUST_SHA") == new["profile_sha256"]
                    and keys.get("RUNTIME_SHA") == new["profile"]["manifest"]
                    and keys.get("CATALOG_SHA") == new["profile"]["catalog"]
                    and "AUTH_SHA" in keys and keys["AUTH_SHA"] is None
                    and not any(k.startswith("OPERATIONAL_") or k == "ACCOUNT_RESERVATION_SHA" for k in keys))
            held = _source_read(state_path/"trades.c11.paper.sqlite")[1]["held"]
            slots = _source_read(state_path/"intents.sqlite")[1]["active_slots"]
            require(held == slots)
            require(verify_quiescent_archive(state, archive, plan) == held)
            require(ordinary_snapshot(pins,daemon) == st)

        if recover:
            return change.recover_verified_profile(root, lease, expected_old_sha=plan["old_installed_sha"],
                expected_new_sha=plan["next_installed_sha"], final_owner_verification=reobserve)
        return change.commit_verified_profile(root, lease, old=current, expected_identity=identity,
                                               candidate=proposed, final_owner_verification=reobserve)


def main(argv):
    try:
        require(argv in ([], ["--recover"]))
        if argv:
            print("PAPER_ORDINARY_PROFILE_RECOVERY_NO_START", select(recover=True))
        else:
            print("PAPER_ORDINARY_PROFILE_SELECTED_NO_START", select())
        return 0
    except (OSError, ValueError, RuntimeError, TypeError, KeyError):
        print(change.DENIED, file=sys.stderr)
        return 2


def make_final_archive(root, verify_lease):
    """Build exact stopped historical-state backup in fixed root custody.

    This does not approve the archive, transfer any private data, or activate
    the next profile. External independent restore happens separately.
    """
    from .a1_owner_daemon_inventory import (
                                           _path_components, check_retired_ordinary_scope)
    from .a1_supervisor_runtime import _call
    from .a1_ordinary_docker_access import (disjoint_public_paper_digest,ordinary_snapshot,
                                             require_ordinary_daemon,require_private_paper_custody)
    from .a1_independent_restore_review import _source_read

    plan_bytes, plan = small_approval(root, "ordinary-retirement-approval.json")
    require(set(plan) == {"schema", "epoch", "old_cid", "installed_sha", "daemon_pins", "owner_daemon",
                          "entry_custody_sha", "public_disjoint_sha"}
            and plan["schema"] == "C11_ORDINARY_OWNER_RETIREMENT_ARCHIVE_V1"
            and type(plan["epoch"]) is str and HEX32.fullmatch(plan["epoch"])
            and all(change.is_hex(plan[k]) for k in ("old_cid", "installed_sha", "entry_custody_sha", "public_disjoint_sha"))
            and type(plan["daemon_pins"]) is dict and all(type(k) is str and k.isascii() and k.isdigit()
                and str(int(k)) == k and type(v) is list for k,v in plan["daemon_pins"].items())
            and type(plan["owner_daemon"]) is int)
    pins = {int(k):tuple(v) for k,v in plan["daemon_pins"].items()}
    daemon = plan["owner_daemon"]
    require(daemon in pins)
    installed, _ = change._read(root, change.PROFILE)
    require(change.digest(installed) == plan["installed_sha"])
    install = json.loads(installed)
    require(install["profile"]["paper_only"] is True)
    instance_record(root, plan["entry_custody_sha"])
    require_no_legacy_launch_entry()
    with ExitStack() as close:
        basedir = opened_directory(EPOCHS, close)
        exact_owner_directory(basedir)
        epoch = opened_directory(plan["epoch"], close, relative=basedir)
        exact_owner_directory(epoch)
        source = opened_directory("state", close, relative=epoch)
        state = os.fstat(source)
        require((state.st_uid,state.st_gid,stat.S_IMODE(state.st_mode)) == (1000,2000,0o700))
        fd = os.open("c11-paper.writer.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=source)
        close.callback(os.close,fd)
        lock = os.fstat(fd)
        require(stat.S_ISREG(lock.st_mode) and (lock.st_uid,lock.st_gid,stat.S_IMODE(lock.st_mode),lock.st_nlink)
                == (1000,2000,0o600,1))
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        destbase = opened_directory(ARCHIVES, close, relative=root)
        exact_owner_directory(destbase)
        dest = opened_directory(plan["epoch"],close,relative=destbase)
        exact_owner_directory(dest)
        require(not change._named_exists(dest,"old-final.tar"))
        state_path = EPOCHS / plan["epoch"] / "state"

        def observe():
            verify_lease()
            require(change._read(root,"ordinary-retirement-approval.json")[0]==plan_bytes
                    and change._read(root,change.PROFILE)[0]==installed
                    and change._same(state,state_path.lstat())
                    and change._same(lock,os.stat("c11-paper.writer.lock",dir_fd=source,follow_symlinks=False)))
            access=instance_record(root,plan["entry_custody_sha"])
            require_ordinary_daemon(daemon,pins[daemon],access)
            old,=json.loads(_call(("inspect","--type","container",plan["old_cid"])))
            require(old["Id"]==plan["old_cid"] and old["Image"]==install["worker_image"]
                    and old["State"]["Status"]=="exited" and old["State"]["Running"] is False
                    and old["State"]["Pid"]==0 and old["HostConfig"]["RestartPolicy"]["Name"]=="no"
                    and old["Config"]["User"]=="1000:2000")
            account,=[m for m in old["Mounts"] if m["Destination"]=="/c11-paper"]
            require(account["Type"]=="volume" and account["RW"] is True)
            roots={p:Path("/proc")/str(p)/"root" for p in pins}
            chain=_path_components(roots[daemon],str(state_path))
            require(chain[-1]==(state.st_dev,state.st_ino))
            snapshot=ordinary_snapshot(pins,daemon)
            check_retired_ordinary_scope(snapshot,namespace_roots=roots,state_ancestor_chain=chain,
                        protected={chain[-1]},scoped_daemon=daemon,scoped_volume=account["Name"],predecessor=old["Id"])
            require_private_paper_custody(snapshot,daemon)
            require(disjoint_public_paper_digest(snapshot,owner=daemon,namespace_roots=roots,state_chain=chain)
                    ==plan["public_disjoint_sha"])
            return snapshot

        before=observe()
        held=_source_read(state_path/"trades.c11.paper.sqlite")[1]["held"]
        require(held==_source_read(state_path/"intents.sqlite")[1]["active_slots"])
        return seal_final_archive(source,dest,lambda:require(observe()==before))


def seal_final_archive(source,dest,recheck):
    """Internal snapshot helper; caller holds original writer and owner locks."""
    import secrets
    entries=set(os.listdir(source))
    require(entries in (NAMES,NAMES|SIDECARS) and not change._named_exists(dest,"old-final.tar"))
    frozen={}
    for n in entries:
        st=os.stat(n,dir_fd=source,follow_symlinks=False)
        require(stat.S_ISREG(st.st_mode) and (st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode),st.st_nlink)
                ==(1000,2000,0o600,1) and 0<=st.st_size<=2**30)
        frozen[n]=change._identity(st)
    temp=".final-archive-"+secrets.token_hex(16)
    fd=os.open(temp,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o400,dir_fd=dest)
    try:
        with os.fdopen(fd,"w+b") as copy:
            with tarfile.open(fileobj=copy,mode="w") as target:
                for name in sorted(entries):
                    f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=source)
                    with os.fdopen(f,"rb") as file:
                        st=os.fstat(file.fileno())
                        require(change._identity(st)==frozen[name])
                        info=tarfile.TarInfo(name)
                        info.size,info.uid,info.gid,info.mode=st.st_size,1000,2000,0o600
                        target.addfile(info,file)
                        require(change._identity(os.fstat(file.fileno()))==frozen[name])
            require(set(os.listdir(source))==entries and all(change._identity(os.stat(n,dir_fd=source,
                    follow_symlinks=False))==st for n,st in frozen.items()))
            copy.flush()
            os.fsync(copy.fileno())
            copy.seek(0)
            result,size=_file_digest(copy)
        recheck()
        require(not change._named_exists(dest,"old-final.tar"))
        os.rename(temp,"old-final.tar",src_dir_fd=dest,dst_dir_fd=dest)
        os.fsync(dest)
        fd=os.open("old-final.tar",os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=dest)
        with os.fdopen(fd,"rb") as file:
            require(_file_digest(file)==(result,size))
        return dict(archive_sha=result,bytes=size,file_count=len(entries),writer_fenced=True,activation_authorized=False)
    finally:
        try:
            os.unlink(temp,dir_fd=dest)
        except FileNotFoundError:
            pass


def archive_main(argv):
    try:
        require(argv==[])
        with change.release_serialization() as (root,lease):
            change.require_clear_selection(root)
            print(json.dumps(make_final_archive(root,lease),sort_keys=True))
        return 0
    except (OSError,ValueError,RuntimeError,TypeError,KeyError):
        print(change.DENIED,file=sys.stderr)
        return 2
