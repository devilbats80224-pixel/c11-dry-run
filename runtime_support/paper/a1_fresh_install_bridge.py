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


def outbound_disabled_network():
    # The bridge must reside in its dedicated engine net namespace. Its
    # approved local bridge has no host uplink; do not alter route tables.
    for path in ("/proc/net/route","/proc/net/ipv6_route"):
        rows=Path(path).read_text().splitlines()
        for row in rows[1:] if path.endswith("/route") else rows:
            f=row.split()
            if path.endswith("/route"):
                if f[1]=="00000000" and f[0]!="lo" and int(f[3],16)&1:
                    raise ValueError(DENIED)
            elif f[0]=="0"*32 and f[1]=="00" and f[-1]!="lo" and int(f[-2],16)&1:
                raise ValueError(DENIED)


def mount_scope(path):
    subprocess.run(("/usr/bin/mount","--bind",str(path),str(path)),check=True)
    try:
        subprocess.run(("/usr/bin/mount","-o","remount,bind,rw,nosuid,nodev,noexec",str(path)),check=True)
    except BaseException:
        subprocess.run(("/usr/bin/umount",str(path)),check=False)
        raise


def _review_operational_enrollment(writer_fd, read_protected_stage):
    """Collect enrollment evidence behind the canonical exclusive writer.

    Internal only. The owner controller must call with the installed state FD
    and independently verified stage reader. No current CLI selects it, and
    the callback cannot supply activation consent to this bridge. The caller
    keeps the existing approved lifecycle scope; this function only reviews it.
    """
    opened=os.fstat(writer_fd)
    if not stat.S_ISREG(opened.st_mode) or opened.st_nlink!=1:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_WRITER_SCOPE_REFUSED")
    try:
        fcntl.flock(writer_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise PermissionError("PAPER_OWNER_ENROLLMENT_WRITER_ACTIVE") from exc
    try:
        record=read_protected_stage()
        if (not os.path.samestat(opened,os.fstat(writer_fd))
                or type(record) is not dict or record.get("activation_authorized") is not False):
            raise PermissionError("PAPER_OWNER_ENROLLMENT_REVIEW_REFUSED")
        return record
    finally:
        fcntl.flock(writer_fd,fcntl.LOCK_UN)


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

    def read():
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

    return _review_operational_enrollment(writer_fd,read)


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

    def read():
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

    return _review_operational_enrollment(writer_fd,read)


def main(argv):
    try:
        if os.geteuid()!=0:
            raise ValueError(DENIED)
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
