"""Exact prepared-container bridge for the already-installed private engine.

It creates only an empty new epoch, never starts a Worker or changes a host
permission, service, engine, publisher, network or the installed profile.
"""
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time

from .a1_supervisor_runtime import _call, _listing, _read_installed
from .oi20_publication_gate import PATH as PUBLIC_RELATIVE, VOLUME, fresh_a1_header

ROOT=Path("/data/trading/c11-supervisor-fresh")
DATA=ROOT/"engine-data"
EPOCHS=ROOT/"epochs"
NETWORK="c11-fresh-internal"
DENIED="C11_A1_INSTALL_BRIDGE_REFUSED"
NATIVE=["python","-B","/opt/c11_owned_modules/release_stage.py"]
NONE=("--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges",
      "--user","1000:2000","--ipc","private")


def validate_engine(engine, network, profile, mount_rows, *, effective_run_id, root=ROOT):
    if (engine.get("DockerRootDir")!=str(root/"engine-data") or engine.get("Architecture") not in ("aarch64","arm64")
            or engine.get("OSType")!="linux" or profile.public_network!=NETWORK
            or network.get("Name")!=NETWORK or network.get("Internal") is not True
            or network.get("Driver")!="bridge" or network.get("Scope")!="local"
            or network.get("Ingress") is not False or network.get("Containers") not in ({},None)):
        raise ValueError(DENIED)
    # Unix path matches the launcher but must resolve to a private tmpfs
    # instance created inside the dedicated daemon mount namespace.
    candidates=[(header.split(),rest.split()) for header,rest in mount_rows if header.split()[4]=="/run"]
    selected=[(a,b) for a,b in candidates if type(effective_run_id) is int and a[0]==str(effective_run_id)]
    target=[(header.split(),rest.split()) for header,rest in mount_rows if header.split()[4]==str(root)]
    if (len(selected)!=1 or len({a[0] for a,_ in candidates})!=len(candidates)
            or any(a[1]==str(effective_run_id) for a,_ in candidates)
            or selected[0][1][0]!="tmpfs" or len(target)!=1
            or not {"rw","nosuid","nodev","noexec"}<=set(selected[0][0][5].split(","))
            or target[0][1][0]!="ext4" or any(s.startswith(("shared:","master:","propagate_from:")) for s in
                                             selected[0][0][6:]+target[0][0][6:])):
        raise ValueError(DENIED)
    return True



def effective_run_mount_id():
    """Read the visible kernel mount ID, not the first covered path row."""
    fd=os.open("/run",os.O_PATH|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        lines=Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines()
        ids=[line.split(":",1)[1].strip() for line in lines if line.startswith("mnt_id:")]
        if len(ids)!=1 or re.fullmatch("[1-9][0-9]*",ids[0]) is None:
            raise ValueError(DENIED)
        return int(ids[0])
    finally:os.close(fd)


def require_transaction_paths(root, epochs, state, control):
    def owned(path,uid,gid,mode):
        f=path.lstat()
        if (not stat.S_ISDIR(f.st_mode) or (f.st_uid,f.st_gid)!=(uid,gid)
                or stat.S_IMODE(f.st_mode)!=mode):
            raise ValueError(DENIED)
        return f
    outer=owned(root,0,0,0o700)
    owned(epochs,0,0,0o700)
    data=owned(state,1000,2000,0o700)
    authority=owned(control,0,2000,0o750)
    if outer.st_dev!=data.st_dev or data.st_dev!=authority.st_dev:
        raise ValueError(DENIED)
    if os.listdir(state) or set(os.listdir(control))!={"public-market.sock"}:
        raise ValueError(DENIED)
    node=(control/"public-market.sock").lstat()
    if (not stat.S_ISSOCK(node.st_mode) or (node.st_uid,node.st_gid)!=(0,2000)
            or stat.S_IMODE(node.st_mode)!=0o660):
        raise ValueError(DENIED)


def exact_activation_asset_probe(image):
    # Same native verifier and final image; no state, socket, publisher or network.
    return ("run","--rm","--pull","never",*NONE,"--entrypoint","python",image,
            "-B","-c",'import sys;sys.path.insert(0,"/opt/c11_owned_modules");'
            'from release_stage import verify_activation_assets;verify_activation_assets();'
            'print("C11_FINAL_ACTIVATION_ASSETS_PRESENT")')


def verify_activation_asset_probe(image, *, call=_call):
    try:
        receipt=call(exact_activation_asset_probe(image))
    except subprocess.TimeoutExpired as exc:
        raise ValueError("C11_FINAL_ACTIVATION_ASSET_CHECK_TIMEOUT") from exc
    except RuntimeError as exc:
        raise ValueError("C11_FINAL_ACTIVATION_ASSET_CHECK_FAILED") from exc
    if b"C11_FINAL_ACTIVATION_ASSETS_PRESENT" not in receipt.splitlines():
        raise ValueError("C11_FINAL_ACTIVATION_ASSET_CHECK_FAILED")


def exact_empty_native_seed(image,state):
    mount="type=volume,src="+state+",dst=/c11-paper,volume-nocopy"
    return ("run","--rm","--pull","never",*NONE,"--mount",mount,
            "--tmpfs","/tmp:rw,nosuid,nodev,noexec,uid=1000,gid=2000,mode=0700",
            "--entrypoint","python",image,"-B","/opt/c11_owned_modules/fresh_supervisor_seed.py",
            "--fresh-empty-native-state")


def verify_seed_receipt(argv, *, call=None):
    if call is None:
        call=_call
    try:
        receipt=call(argv)
    except subprocess.TimeoutExpired as exc:
        raise ValueError("C11_FRESH_NATIVE_SEED_TIMEOUT") from exc
    except RuntimeError as exc:
        raise ValueError("C11_FRESH_NATIVE_SEED_FAILED") from exc
    if b"C11_FRESH_EMPTY_NATIVE_SCHEMA_CREATED" not in receipt.splitlines():
        raise ValueError("C11_FRESH_NATIVE_SEED_FAILED")


def seed_and_create_argv(profile,image,state,authority):
    def m(name,dst,readonly=False):
        return "type=volume,src="+name+",dst="+dst+(",readonly" if readonly else "")+",volume-nocopy"
    rw=("--mount",m(state,"/c11-paper"))
    ro=("--mount",m(VOLUME,"/oi20-docker-publication",True),
        "--mount",m(authority,"/run/c11-paper-supervisor",True))
    seed=exact_empty_native_seed(image,state)
    create=("create","--pull","never","--network",NETWORK,*NONE[2:],"--restart","no",
            "--label","com.c11.paper-supervisor.install-sha256="+profile.profile_sha256,
            *rw,*ro,image)
    return seed,create


def verify_no_outbound_default(ipv4,ipv6):
    """Same no-default-route contract, reusable for a pinned worker netns."""
    ip4=ipv4.splitlines()
    if not ip4 or ip4[0].split()[:4]!=["Iface","Destination","Gateway","Flags"]:
        raise ValueError(DENIED)
    for row in ip4[1:]:
        f=row.split()
        if len(f)<4 or (f[1]=="00000000" and f[0]!="lo" and int(f[3],16)&1):
            raise ValueError(DENIED)
    for row in ipv6.splitlines():
        f=row.split()
        if len(f)!=10 or (f[0]=="0"*32 and f[1]=="00" and f[-1]!="lo" and int(f[-2],16)&1):
            raise ValueError(DENIED)


def outbound_disabled_network():
    # The bridge must reside in its existing dedicated engine net namespace.
    verify_no_outbound_default(Path("/proc/net/route").read_text(),Path("/proc/net/ipv6_route").read_text())


def mount_scope(path):
    subprocess.run(("/usr/bin/mount","--bind",str(path),str(path)),check=True)
    try:
        subprocess.run(("/usr/bin/mount","-o","remount,bind,rw,nosuid,nodev,noexec",str(path)),check=True)
    except BaseException:
        subprocess.run(("/usr/bin/umount",str(path)),check=False)
        raise


def _review_operational_enrollment(state_fd, read_protected_stage):
    """Use a fresh canonical writer OFD retained through the whole callback.

    Never borrow or unlock the caller's prior writer descriptor. Closing our
    private description releases only this review lease.
    """
    name="c11-paper.writer.lock"
    fd=os.open(name,os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=state_fd)
    try:
        opened=os.fstat(fd)
        def same():
            return (stat.S_ISREG(opened.st_mode) and opened.st_nlink==1
                    and os.path.samestat(opened,os.fstat(fd))
                    and os.path.samestat(opened,os.stat(name,dir_fd=state_fd,follow_symlinks=False)))
        if not same():
            raise PermissionError("PAPER_OWNER_ENROLLMENT_WRITER_SCOPE_REFUSED")
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise PermissionError("PAPER_OWNER_ENROLLMENT_WRITER_ACTIVE") from exc
        if not same():
            raise PermissionError("PAPER_OWNER_ENROLLMENT_WRITER_SCOPE_REFUSED")
        record=read_protected_stage(fd)
        if (not same() or type(record) is not dict or record.get("activation_authorized") is not False):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_REVIEW_REFUSED")
        return record
    finally:
        os.close(fd)


def _build_stopped_owner_enrollment(*, state_fd, authority_fd, registry_account_fd,
                                     reservation_fd, writer_fd):
    """Internal readback for descriptors already pinned by the owner installer.

    Never use CLI inputs for these descriptors. The next lifecycle step still
    needs a protected installed release that admits this actual pin and exact
    candidate, and unambiguous predecessor and backup authorization.
    """
    from .a1_owner_enrollment_plan import build_plan
    if os.geteuid()!=0:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_OWNER_REFUSED")

    def read(lease_fd):
        if not os.path.samestat(os.fstat(lease_fd),os.fstat(writer_fd)):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_FD_REFUSED")
        control=os.fstat(authority_fd)
        reservation=os.fstat(reservation_fd)
        writer=os.fstat(writer_fd)
        if (not os.path.samestat(reservation,os.stat("account-transition.lock",
                    dir_fd=authority_fd,follow_symlinks=False))
                or not os.path.samestat(writer,os.stat("c11-paper.writer.lock",
                    dir_fd=state_fd,follow_symlinks=False))):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_FD_REFUSED")
        return build_plan(control=control,authority=control,state=os.fstat(state_fd),
                          reservation=reservation,writer=writer,
                          registry_account=os.fstat(registry_account_fd))

    return _review_operational_enrollment(state_fd,read)


def _attach_verified_restore(observed,state_fd):
    from .a1_independent_restore_review import review_restore, NAMES
    if type(observed) is not dict or type(observed.get("restore")) is not dict:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_RESTORE_SCOPE_REFUSED")
    config=observed["restore"]
    if set(config)!={"source","restored","archive","archive_sha"} or "backup_restore_sha" in observed:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_RESTORE_SCOPE_REFUSED")
    source=Path(config["source"])
    state=os.fstat(state_fd)
    if (not source.is_absolute() or source.name!="state"
            or source.parent.name!=observed.get("epoch")
            or not os.path.samestat(source.lstat(),state)):
        raise PermissionError("PAPER_OWNER_ENROLLMENT_RESTORE_SCOPE_REFUSED")
    fresh_ids={}
    for name in NAMES:
        item=os.stat(name,dir_fd=state_fd,follow_symlinks=False)
        fresh_ids[name]=(item.st_dev,item.st_ino)
    restore=review_restore(source,config["restored"],archive=config["archive"],
                           archive_sha=config["archive_sha"],epoch=observed["epoch"],
                           expected_live_inodes=fresh_ids)
    if restore["activation_authorized"] is not False:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_RESTORE_SCOPE_REFUSED")
    return {k:v for k,v in observed.items() if k!="restore"}|dict(backup_restore_sha=restore["restore_sha"])


def _issue_stopped_owner_review(*, predecessor_cid, state_fd, writer_fd,
                                review_directory_fd, policy_directory_fd, now_ms,
                                collect_protected_scope):
    """Owner-orchestrator seam; not an operational start CLI.

    The installed protected collector still must establish exact backup restore,
    all-engine alias census, held ledger and native pending and final release
    provenance. None can come from an ordinary caller or this helper alone.
    """
    from .a1_owner_enrollment_plan import issue_review_from_stopped_owner
    if os.geteuid()!=0 or type(predecessor_cid) is not str or not re.fullmatch(r"[a-f0-9]{64}",predecessor_cid):
        raise PermissionError("PAPER_OWNER_ENROLLMENT_OWNER_REFUSED")

    def stopped():
        native=_listing(_call(("inspect","--type","container",predecessor_cid)),DENIED)
        if (native.get("Id")!=predecessor_cid or native["State"]["Running"] is not False
                or native["State"]["Status"]!="exited" or native["State"]["Pid"]!=0
                or native["HostConfig"]["RestartPolicy"]["Name"]!="no"
                or native["Config"]["User"]!="1000:2000"):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_PREDECESSOR_NOT_STOPPED")
        return native

    def read(lease_fd):
        if not os.path.samestat(os.fstat(lease_fd),os.fstat(writer_fd)):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_FD_REFUSED")
        before=stopped()
        installed=_read_installed()
        if (installed.worker_image!=before["Image"]
                or sha256(installed.profile_json).hexdigest()!=installed.profile_sha256):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_INSTALLED_PROFILE_REFUSED")
        if not os.path.samestat(os.fstat(writer_fd),os.stat("c11-paper.writer.lock",
                dir_fd=state_fd,follow_symlinks=False)):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_FD_REFUSED")
        observed=_attach_verified_restore(collect_protected_scope(before),state_fd)
        after=stopped()
        if (installed!=_read_installed() or not os.path.samestat(os.fstat(writer_fd),os.stat("c11-paper.writer.lock",
                    dir_fd=state_fd,follow_symlinks=False))
                or before!=after or type(observed) is not dict
                or observed.get("previous_cid")!=before["Id"]
                or observed.get("previous_image")!=before["Image"]
                or "predecessor_profile_sha" in observed):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_SCOPE_DRIFT")
        return issue_review_from_stopped_owner(
            review_directory_fd=review_directory_fd,policy_directory_fd=policy_directory_fd,
            observed=observed|dict(predecessor_profile_sha=installed.profile_sha256),now_ms=now_ms)

    return _review_operational_enrollment(state_fd,read)


def prepare_operational_enrollment(epoch):
    """Existing owner command: read-only sealed enrollment preflight.

    Epoch is only a selector into root-owned preapproval. This validates a
    stopped original and the already installed same-inode account registry;
    it never writes a review, runs a container, installs or switches profiles.
    """
    from contextlib import ExitStack
    from .a1_owner_enrollment_plan import _read_fixed_owner_record, _verify_owner_review
    from .a1_supervisor_runtime import INSTALL_PATH, DIR_FLAGS
    if os.geteuid()!=0 or type(epoch) is not str or not re.fullmatch(r"[0-9a-f]{32}",epoch):
        raise PermissionError("PAPER_OWNER_ENROLLMENT_OWNER_REFUSED")
    with ExitStack() as close:
        def opened(name,flags,*,relative=None):
            fd=os.open(name,flags,dir_fd=relative)
            close.callback(os.close,fd)
            return fd
        root=opened(INSTALL_PATH,DIR_FLAGS)
        owner_dir=opened("operational-owner-reviews",DIR_FLAGS,relative=root)
        owner_stat=os.fstat(owner_dir)
        if (owner_stat.st_uid,owner_stat.st_gid,stat.S_IMODE(owner_stat.st_mode))!=(0,0,0o700):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_CUSTODY_REFUSED")
        policy=opened(epoch,DIR_FLAGS,relative=owner_dir)
        approved=_read_fixed_owner_record(policy,"approved-operational-release.json")
        review=dict(approved,purpose="C11_SAME_ACCOUNT_OWNER_ENROLLMENT_REVIEW_V1")
        _verify_owner_review(review,{k:v for k,v in review.items()
                             if k not in ("purpose","issued_ms","expires_ms")},time.time_ns()//1_000_000)
        old=approved.get("previous_cid")
        if (approved.get("epoch")!=epoch or approved.get("purpose")!="C11_PROTECTED_OPERATIVE_RELEASE_REVIEW_V1"
                or type(old) is not str or not re.fullmatch(r"[a-f0-9]{64}",old)):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_POLICY_MISMATCH")
        original=_listing(_call(("inspect","--type","container",old)),DENIED)
        installed=_read_installed()
        if (original.get("Id")!=old or original["Image"]!=installed.worker_image
                or original["Image"]!=approved.get("previous_image")
                or original["State"]["Running"] is not False or original["State"]["Status"]!="exited"
                or original["State"]["Pid"]!=0 or original["HostConfig"]["RestartPolicy"]["Name"]!="no"
                or original["Config"]["User"]!="1000:2000"
                or sha256(installed.profile_json).hexdigest()!=installed.profile_sha256
                or installed.profile_sha256!=approved.get("predecessor_profile_sha")):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_PREDECESSOR_NOT_STOPPED")
        ep=opened(EPOCHS,DIR_FLAGS)
        unit=opened(epoch,DIR_FLAGS,relative=ep)
        state=opened("state",DIR_FLAGS,relative=unit)
        control=opened("control",DIR_FLAGS,relative=unit)
        state_id=os.fstat(state)
        registry=opened("operational-account-holds",DIR_FLAGS,relative=root)
        account=opened(f"{state_id.st_dev:x}-{state_id.st_ino:x}",DIR_FLAGS,relative=registry)
        reader=os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK
        writer=opened("c11-paper.writer.lock",reader,relative=state)
        reserve=opened("account-transition.lock",reader,relative=control)
        plan=_build_stopped_owner_enrollment(state_fd=state,authority_fd=control,
                    registry_account_fd=account,reservation_fd=reserve,writer_fd=writer)
        if plan["sha"]!=approved.get("account_sha"):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_POLICY_MISMATCH")
        return dict(scope="PAPER_OWNER_ENROLLMENT_MATCHED",stage_pin=plan["sha"],
                    activation_authorized=False)


def _owner_backup_channel(receipt, epoch, account_sha, incoming, outgoing):
    """Require the approved owner launcher to bind the actual inherited endpoints."""
    if (type(receipt) is not dict or set(receipt)!={"schema","epoch","account_sha","stdin","stdout","expires_ms"}
            or receipt["schema"]!="C11_OWNER_BACKUP_CHANNEL_V1" or receipt["epoch"]!=epoch
            or receipt["account_sha"]!=account_sha or type(receipt["expires_ms"]) is not int
            or not 0<receipt["expires_ms"]-time.time_ns()//1_000_000<=90_000):
        raise PermissionError("PAPER_OWNER_BACKUP_CHANNEL_REFUSED")
    facts=[]
    for stream,mode in ((incoming,os.O_RDONLY),(outgoing,os.O_WRONLY)):
        fd=stream.fileno()
        st=os.fstat(fd)
        if not stat.S_ISFIFO(st.st_mode) or fcntl.fcntl(fd,fcntl.F_GETFL)&os.O_ACCMODE!=mode:
            raise PermissionError("PAPER_OWNER_BACKUP_CHANNEL_REFUSED")
        facts.append([st.st_dev,st.st_ino])
    if facts[0]==facts[1] or facts!=[receipt["stdin"],receipt["stdout"]]:
        raise PermissionError("PAPER_OWNER_BACKUP_CHANNEL_REFUSED")


def backup_operational_enrollment(epoch, owner_input, owner_output):
    """Existing protected owner entry, recovery evidence only; never starts."""
    from contextlib import ExitStack
    import tempfile
    from .a1_owner_backup_exchange import build_archive,exchange_pair
    from .a1_owner_enrollment_plan import _read_fixed_owner_record, build_plan
    from .a1_supervisor_runtime import INSTALL_PATH, DIR_FLAGS
    # Rejects missing installation/enrollment, active predecessor, malformed
    # epoch and any unreviewed account before opening the backup sender.
    initial=prepare_operational_enrollment(epoch)
    with ExitStack() as resources:
        def opened(name,*,relative=None):
            fd=os.open(name,DIR_FLAGS,dir_fd=relative)
            resources.callback(os.close,fd)
            return fd
        root=opened(INSTALL_PATH)
        reviews=opened("operational-owner-reviews",relative=root)
        review=opened(epoch,relative=reviews)
        policy=_read_fixed_owner_record(review,"approved-operational-release.json")
        target=_read_fixed_owner_record(review,"approved-external-backup.json")
        channel=_read_fixed_owner_record(review,"owner-backup-channel.json")
        _owner_backup_channel(channel,epoch,initial["stage_pin"],owner_input,owner_output)
        if (set(target)!={"schema","epoch","volume_uuid","account_sha"}
                or target["schema"]!="C11_OWNER_EXTERNAL_BACKUP_APPROVAL_V1" or target["epoch"]!=epoch
                or target["account_sha"]!=initial["stage_pin"]
                or type(target["volume_uuid"]) is not str or not re.fullmatch(
                    r"[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}",target["volume_uuid"])):
            raise PermissionError("PAPER_OWNER_BACKUP_SCOPE_REFUSED")
        stage=opened("backup-stage",relative=review)
        stage_stat=os.fstat(stage)
        if stage_stat.st_uid!=0 or stat.S_IMODE(stage_stat.st_mode)!=0o700:
            raise PermissionError("PAPER_OWNER_BACKUP_SCOPE_REFUSED")
        units=opened(EPOCHS)
        unit=opened(epoch,relative=units)
        state=opened("state",relative=unit)
        auth=opened("control",relative=unit)
        registry=opened("operational-account-holds",relative=root)
        si=os.fstat(state)
        account=opened(f"{si.st_dev:x}-{si.st_ino:x}",relative=registry)
        rv=os.open("account-transition.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=auth)
        resources.callback(os.close,rv)
        source=EPOCHS/epoch/"state"
        def stopped():
            cid=policy["previous_cid"]
            d=_listing(_call(("inspect","--type","container",cid)),DENIED)
            if (d.get("Id")!=cid or d["Image"]!=policy["previous_image"] or
                    d["State"]["Running"] is not False or d["State"]["Pid"]!=0
                    or d["State"]["Status"]!="exited" or d["HostConfig"]["RestartPolicy"]["Name"]!="no"):
                raise PermissionError("PAPER_OWNER_BACKUP_PREDECESSOR_NOT_STOPPED")
            points={m["Destination"]:m for m in d["Mounts"]}
            def named_volume(dest,readonly,expected_fd):
                m=points[dest]
                if m["Type"]!="volume" or m["RW"] is not (not readonly):
                    raise PermissionError("PAPER_OWNER_BACKUP_MOUNT_REFUSED")
                vol=_listing(_call(("volume","inspect",m["Name"])),DENIED)
                device=Path(vol["Options"]["device"])
                if (vol["Name"]!=m["Name"] or not device.is_absolute()
                        or not os.path.samestat(device.lstat(),os.fstat(expected_fd))):
                    raise PermissionError("PAPER_OWNER_BACKUP_MOUNT_REFUSED")
                return [device.stat().st_dev,device.stat().st_ino]
            require_same=("/c11-paper","/run/c11-paper-supervisor")
            if not all(k in points for k in require_same):
                raise PermissionError("PAPER_OWNER_BACKUP_MOUNT_REFUSED")
            named_volume("/c11-paper",False,state)
            named_volume("/run/c11-paper-supervisor",True,auth)
            return d
        def under(lease_fd):
            before=stopped()
            installed=_read_installed()
            exact=build_plan(control=os.fstat(auth),authority=os.fstat(auth),state=os.fstat(state),
                reservation=os.fstat(rv),writer=os.fstat(lease_fd),registry_account=os.fstat(account))
            if (exact["sha"]!=initial["stage_pin"] or installed.worker_image!=before["Image"]
                    or installed.profile_sha256!=policy["predecessor_profile_sha"]
                    or sha256(installed.profile_json).hexdigest()!=installed.profile_sha256
                    or not os.path.samestat(os.fstat(state),source.lstat())):
                raise PermissionError("PAPER_OWNER_BACKUP_SCOPE_REFUSED")
            _owner_backup_channel(channel,epoch,initial["stage_pin"],owner_input,owner_output)
            with tempfile.TemporaryDirectory(prefix="paper-proof-",dir=f"/proc/self/fd/{stage}") as scratch:
                archive,custody=build_archive(source,scratch,epoch=epoch,lease_fd=lease_fd)
                def external(received):
                    # The existing owner authority independently places this
                    # fixed, protected confirmation after the actual restore.
                    evidence=_read_fixed_owner_record(review,"verified-external-restore.json")
                    if (set(evidence)!={"schema","epoch","archive_sha","external_restore_sha"}
                            or evidence["schema"]!="C11_OWNER_EXTERNAL_RESTORE_CONFIRMED_V1"
                            or evidence["epoch"]!=epoch or evidence["archive_sha"]!=custody["archive_sha"]):
                        raise PermissionError("PAPER_OWNER_BACKUP_RESTORE_UNCONFIRMED")
                    return evidence["external_restore_sha"]
                proof=exchange_pair(archive,custody,owner_input=owner_input,owner_output=owner_output,
                                    protected_volume_uuid=target["volume_uuid"],verify_custody=external)
                if before!=stopped() or installed!=_read_installed() or not os.path.samestat(os.fstat(state),source.lstat()):
                    raise PermissionError("PAPER_OWNER_BACKUP_SCOPE_DRIFT")
                return proof
        return _review_operational_enrollment(state,under)


def main(argv):
    try:
        if os.geteuid()!=0:
            raise ValueError(DENIED)
        if len(argv)==2 and argv[0]=="--backup-operational-enrollment":
            if sys.stdin.isatty() or sys.stdout.isatty():
                raise PermissionError("PAPER_OWNER_BACKUP_CHANNEL_REFUSED")
            result=backup_operational_enrollment(argv[1],sys.stdin.buffer,sys.stdout.buffer)
            print(json.dumps(result,sort_keys=True),file=sys.stderr)
            return 0
        if len(argv)==2 and argv[0]=="--continue-operational-selected":
            from .a1_owner_selected_capsule import continue_installed_selection
            print(json.dumps(continue_installed_selection(argv[1]),sort_keys=True))
            return 0
        if len(argv)==2 and argv[0]=="--verify-operational-selected-preboot":
            from .a1_owner_selected_preboot import verify_running_preboot
            print(json.dumps(verify_running_preboot(argv[1]),sort_keys=True))
            return 0
        if len(argv)==2 and argv[0]=="--verify-operational-enrollment":
            print(json.dumps(prepare_operational_enrollment(argv[1]),sort_keys=True))
            return 0
        if argv==["--allocate-empty-dirs"]:
            outer=ROOT.lstat()
            parent=EPOCHS.lstat()
            if any((x.st_uid,x.st_gid,stat.S_IMODE(x.st_mode))!=(0,0,0o700)
                   or not stat.S_ISDIR(x.st_mode) for x in (outer,parent)):
                raise ValueError(DENIED)
            epoch=secrets.token_hex(16)
            unit=EPOCHS/epoch
            unit.mkdir(mode=0o700,exist_ok=False)
            for name,uid,gid,mode in (("state",1000,2000,0o700),("control",0,2000,0o750)):
                leaf=unit/name
                leaf.mkdir(mode=mode,exist_ok=False)
                os.chown(leaf,uid,gid,follow_symlinks=False)
                os.chmod(leaf,mode)
            print(json.dumps({"epoch":epoch, "state":"EMPTY_DIRS_ONLY","worker_started":False}))
            return 0
        if len(argv)!=1 or not re.fullmatch("[a-f0-9]{32}",argv[0]):
            raise ValueError(DENIED)
        epoch=argv[0]
        profile=_read_installed()
        if (not re.fullmatch("sha256:[a-f0-9]{64}",profile.worker_image)
                or profile.publisher_volume!=VOLUME or profile.publisher_relative_path!=PUBLIC_RELATIVE):
            raise ValueError(DENIED)
        reply=lambda command: json.loads(_call(command))
        engine=reply(("info","--format","{{json .}}"))
        net=_listing(_call(("network","inspect",NETWORK)),DENIED)
        rows=[row.split(" - ",1) for row in Path("/proc/self/mountinfo").read_text().splitlines()]
        validate_engine(engine,net,profile,rows,effective_run_id=effective_run_mount_id())
        outbound_disabled_network()
        root=EPOCHS/epoch
        state,control=root/"state",root/"control"
        require_transaction_paths(ROOT,EPOCHS,state,control)
        publisher=_listing(_call(("volume","inspect",VOLUME)),DENIED)
        pub=Path(publisher["Mountpoint"])
        if (publisher["Name"]!=VOLUME or not pub.is_absolute()
                or not isinstance(publisher.get("Options"),dict) or publisher["Options"].get("o")!="bind,ro"):
            raise ValueError(DENIED)
        expected=json.loads(profile.profile_json)["public_mount"]
        first,second=pub.lstat(),(pub/"published").lstat()
        if [first.st_dev,first.st_ino,second.st_dev,second.st_ino]!=expected:
            raise ValueError(DENIED)
        fd=os.open(pub/"published/latest.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
        with os.fdopen(fd,"rb") as source:
            st=os.fstat(source.fileno())
            if not stat.S_ISREG(st.st_mode) or (st.st_uid, st.st_gid)!=(501,2000) or stat.S_IMODE(st.st_mode)!=0o440:
                raise ValueError(DENIED)
            fresh_a1_header(source.read(128*1024+1),publisher_image=profile.publisher_image,
                            volume_name=VOLUME,relative_path=PUBLIC_RELATIVE)
        image=_listing(_call(("image","inspect",profile.worker_image)),DENIED)
        config=image["Config"]
        if (image["Id"]!=profile.worker_image or image["Os"]!="linux" or image["Architecture"]!="arm64"
                or config["Entrypoint"]!=NATIVE or config.get("Cmd") not in (None,[]) or config["User"]!="1000:2000"
                or sha256(json.dumps(config["Env"],separators=(",",":")).encode()).hexdigest()!=profile.environment_sha256):
            raise ValueError(DENIED)
        verify_activation_asset_probe(profile.worker_image)
        suffix=secrets.token_hex(8)
        namespace="c11-fresh-"+epoch[:16]+"-"+suffix
        labels=("state","control")
        for label,path in zip(labels,(state,control)):
            mount_scope(path)
            name=namespace+"-"+label
            if name in _call(("volume","ls","--quiet")).decode().splitlines():
                raise ValueError(DENIED)
            if _call(("volume","create","--driver","local","--opt","type=none","--opt","o=bind",
                      "--opt","device="+str(path),name)).decode().strip()!=name:
                raise ValueError(DENIED)
        seed,create=seed_and_create_argv(profile,profile.worker_image,namespace+"-state",namespace+"-control")
        verify_seed_receipt(seed)
        cid=_call(create).decode().strip()
        if not re.fullmatch("[a-f0-9]{64}",cid):
            raise ValueError(DENIED)
        print(json.dumps({"state":"A1_NEW_STOPPED_CANDIDATE_PREPARED","cid":cid,"epoch":epoch,
                          "state_volume":namespace+"-state","control_volume":namespace+"-control",
                          "worker_started":False}))
        return 0
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,subprocess.SubprocessError) as exc:
        print(str(exc) if str(exc) in {"C11_FINAL_ACTIVATION_ASSET_CHECK_FAILED",
                                       "C11_FINAL_ACTIVATION_ASSET_CHECK_TIMEOUT",
                                       "C11_FRESH_NATIVE_SEED_TIMEOUT","C11_FRESH_NATIVE_SEED_FAILED"}
              else DENIED,file=sys.stderr)
        return 2


if __name__=="__main__":
    raise SystemExit(main(sys.argv[1:]))
