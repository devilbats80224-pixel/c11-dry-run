"""Executable host-side opening of one approved fresh, paper-only OCI worker.

Call from the already provisioned local privileged supervisor, not from a
remote or general-purpose account. This module does not write installation
authority, configure a network, access venue credentials, or touch old state.
"""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import select
import socket
import stat
import subprocess
import sys

from .a1_oci_scope import verify_created_scope
from .a1_supervisor_permit import create_epoch_permit
from .oi20_publication_gate import PATH as PUBLIC_PATH, fresh_a1_header

HEX=re.compile(r"[0-9a-f]{64}",re.ASCII)
CID=re.compile(r"[0-9a-f]{64}",re.ASCII)
DOCKER="/usr/bin/docker"
NATIVE_READY="C11_A1_SUPERVISOR_CANDIDATE_STARTED_NOT_VERIFIED"
INSTALL_PATH=Path("/etc/c11-paper-supervisor")
DIR_FLAGS=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC


@dataclass(frozen=True)
class Installed:
    worker_image: str
    environment_sha256: str
    public_network: str
    profile_json: bytes
    profile_sha256: str
    publisher_image: str
    publisher_volume: str
    publisher_relative_path: str


def _exact_constructor_preissue(argv):
    # The private VFS engine copies image data when creating this disposable
    # probe. Give only this pre-permit, no-ledger path more wall time; do not
    # extend the native socket deadlines, start, or permit validity.
    if not argv or argv[0]!="run":
        return False
    try:
        app=argv[-4]
        mount=argv[argv.index("--mount")+1]
        match=re.fullmatch(r"type=volume,src=([A-Za-z0-9_.-]+),dst=/run/c11-paper-supervisor,readonly,volume-nocopy",mount)
        return bool(match and tuple(argv)==classifier_probe_argv(app,match.group(1),constructor=True))
    except (IndexError,ValueError):
        return False


def _exact_startup_asset_probe(argv):
    if len(argv)<4 or type(argv[-4]) is not str or not re.fullmatch(r'sha256:[a-f0-9]{64}', argv[-4]):
        return False
    from .a1_fresh_install_bridge import exact_activation_asset_probe
    return tuple(argv)==exact_activation_asset_probe(argv[-4])


def _exact_empty_seed(argv):
    # The VFS copy budget narrowly applies to the native seed's one new
    # isolated state volume. Do not widen Docker create/start deadlines.
    try:
        image=argv[-4]
        mount=argv[argv.index("--mount")+1]
        matched=re.fullmatch(r"type=volume,src=(c11-fresh-[a-f0-9]{16}-[a-f0-9]{16}-state),"
                             r"dst=/c11-paper,volume-nocopy",mount)
        if not matched or not re.fullmatch(r"sha256:[a-f0-9]{64}",image):
            return False
        from .a1_fresh_install_bridge import exact_empty_native_seed
        return tuple(argv)==exact_empty_native_seed(image,matched.group(1))
    except (ValueError,IndexError,TypeError):
        return False


def _call(argv, *, merge_stderr=False):
    # A fixed executable and fixed local engine are part of enrollment.
    runner=subprocess.run((DOCKER,"--host","unix:///var/run/docker.sock",*argv),
        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT if merge_stderr else subprocess.DEVNULL,
        env={"PATH":"/usr/bin:/bin","LANG":"C"},check=False,timeout=120 if _exact_constructor_preissue(argv) or _exact_startup_asset_probe(argv) or _exact_empty_seed(argv) else 20)
    if runner.returncode:
        raise RuntimeError("PAPER_SUPERVISOR_DOCKER_CALL_REFUSED")
    return runner.stdout


def _listing(raw, key):
    records=json.loads(raw)
    if not isinstance(records,list) or len(records)!=1 or not isinstance(records[0],dict):
        raise ValueError(key)
    return records[0]


def classifier_probe_argv(image, authority_volume, *, constructor=False):
    """One approved public classification via local IPC before minting a grant."""
    if not re.fullmatch("sha256:[0-9a-f]{64}",image) or not re.fullmatch(
            "[a-zA-Z0-9][a-zA-Z0-9_.-]{1,62}",authority_volume):
        raise ValueError("PAPER_SUPERVISOR_CLASSIFIER_PROBE_REFUSED")
    time_probe = ('import json;receipt,body=sync("futures","/fapi/v1/time");'
                  'doc=json.loads(body);assert receipt["status"]==200 and set(doc)=={"serverTime"} '
                  'and type(doc["serverTime"]) is int and doc["serverTime"]>0;') if constructor else ""
    return ("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL",
            "--security-opt","no-new-privileges","--user","1000:2000","--ipc","private",
            "--mount","type=volume,src="+authority_volume+",dst=/run/c11-paper-supervisor,readonly,volume-nocopy",
            "--entrypoint","python",image,"-B","-c",
            'import sys;sys.path.insert(0,"/opt/c11_owned_modules");'
            'from public_market import fetch_via_relay;from supervisor_relay import sync;'
            'assert fetch_via_relay(sync).verified;'+time_probe+'print("C11_PREISSUE_CLASSIFIER_PASS")')


def _open_current_publication(source, installed_mount, relative):
    # Only consume a fresh descriptor within the already installed mount.
    # Its inode may change atomically; the two directory identities may not.
    with ExitStack() as scope:
        def hold(fd):
            scope.callback(os.close,fd)
            return fd
        root=hold(os.open(source,DIR_FLAGS))
        published=hold(os.open("published",DIR_FLAGS,dir_fd=root))
        a,b=os.fstat(root),os.fstat(published)
        if [a.st_dev,a.st_ino,b.st_dev,b.st_ino]!=installed_mount or relative!=PUBLIC_PATH:
            raise ValueError("PAPER_SUPERVISOR_PUBLICATION_MOUNT_REFUSED")
        candidate=hold(os.open("latest.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,
                               dir_fd=published))
        if not os.path.samestat(os.fstat(candidate),os.stat("latest.json",dir_fd=published,follow_symlinks=False)):
            raise ValueError("PAPER_SUPERVISOR_PUBLICATION_RACE")
        return os.dup(candidate)


def _archived_constructor_control(authority_fd, constructor_refusal):
    if not constructor_refusal:
        return False
    entries=set(os.listdir(authority_fd))
    base={"prior-installed-profile.json","public-market.sock"}
    complete=base|{"prior-consumed-grant.json","prior-startup-status.json",
        "original-installed-profile.json","original-consumed-grant.json","original-startup-status.json"}
    if entries not in (base,complete):
        raise ValueError("PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
    return entries==complete


def _unique_writer_pid(linux_locks, expected_inode, expected_pid):
    """Prove that an independently identified host PID owns this flock.

    Use only the privileged supervisor's own procfs namespace. The caller
    independently binds PID, start ticks, cgroup, runtime mount identities
    and native startup receipt to the exact Docker CID before and after.
    """
    if type(expected_pid) is not int or expected_pid<2:
        raise ValueError("PAPER_OPERATIONAL_WRITER_PID_REFUSED")
    identity=(os.major(expected_inode.st_dev),os.minor(expected_inode.st_dev),expected_inode.st_ino)
    match=[]
    for line in linux_locks.splitlines():
        f=line.split()
        waiting=len(f)>1 and f[1]=='->'
        if waiting:f=f[:1]+f[2:]
        if len(f)!=8 or not re.fullmatch(r'[a-fA-F0-9]+:[a-fA-F0-9]+:[0-9]+',f[5]):
            continue
        major,minor,inode=f[5].split(':')
        if (int(major,16),int(minor,16),int(inode))==identity:
            match.append((waiting,f[1:5],f[6:]))
    if match!=[(False,['FLOCK','ADVISORY','WRITE',str(expected_pid)],['0','EOF'])]:
        raise ValueError("PAPER_OPERATIONAL_WRITER_OWNER_REFUSED")
    return expected_pid


def _capture_operational_peer(cid,pid,pidfd):
    if os.geteuid()!=0 or CID.fullmatch(cid) is None or type(pid) is not int or pid<=1:
        raise PermissionError("PAPER_OPERATIONAL_PEER_REFUSED")
    watch=select.poll()
    watch.register(pidfd,select.POLLIN)
    info=Path(f"/proc/self/fdinfo/{pidfd}").read_text().splitlines()
    if watch.poll(0) or [line.split() for line in info if line.startswith("Pid:")]!=[["Pid:",str(pid)]]:
        raise PermissionError("PAPER_OPERATIONAL_PEER_PIDFD_REFUSED")
    cfg=_listing(_call(("inspect","--type","container",cid)),"PAPER_OPERATIONAL_PEER_REFUSED")
    if cfg.get("Id")!=cid or cfg["State"]["Running"] is not True or cfg["State"]["Pid"]!=pid:
        raise ValueError("PAPER_OPERATIONAL_PEER_CONTAINER_REFUSED")
    proc=Path("/proc")/str(pid)
    def ticks():
        return int((proc/"stat").read_text().rsplit(") ",1)[1].split()[19])
    first=ticks()
    cgroup_lines=(proc/"cgroup").read_text().splitlines()
    if len(cgroup_lines)!=1 or not cgroup_lines[0].startswith("0::/"):
        raise ValueError("PAPER_OPERATIONAL_PEER_CGROUP_REFUSED")
    def identity(info):
        return info.st_dev,info.st_ino
    root=proc/"root"/"c11-paper"
    ledger=(root/"trades.c11.paper.sqlite").lstat()
    lock=(root/"c11-paper.writer.lock").lstat()
    if not all(stat.S_ISREG(f.st_mode) and f.st_nlink==1 and (f.st_uid,f.st_gid)==(1000,2000)
               and stat.S_IMODE(f.st_mode)==0o600 for f in (ledger,lock)):
        raise ValueError("PAPER_OPERATIONAL_PEER_LEDGER_REFUSED")
    mount=identity((proc/"ns/mnt").stat())
    if ticks()!=first or watch.poll(0):
        raise PermissionError("PAPER_OPERATIONAL_PEER_PIDFD_REFUSED")
    return dict(cid=cid,image=cfg["Image"],host_pid=pid,start_ticks=first,
                cgroup=cgroup_lines[0][3:],mount=mount,ledger=identity(ledger),
                writer=identity(lock),pidfd_alive=True)


def _new_writer_listener(control_fd):
    """Bind only the reserved basename in an authenticated root-controlled mount."""
    if os.geteuid()!=0:
        raise PermissionError("PAPER_OPERATIONAL_LISTENER_OWNER_REFUSED")
    desc=os.fstat(control_fd)
    if (not stat.S_ISDIR(desc.st_mode) or (desc.st_uid,desc.st_gid)!=(0,2000)
            or stat.S_IMODE(desc.st_mode)!=0o750):
        raise PermissionError("PAPER_OPERATIONAL_LISTENER_MOUNT_REFUSED")
    name="operational-writer.sock"
    path=f"/proc/self/fd/{control_fd}/{name}"
    listener=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
    try:
        listener.bind(path)  # refuses existing file; never unlink for retry
        os.chown(name,0,2000,dir_fd=control_fd,follow_symlinks=False)
        os.chmod(name,0o660,dir_fd=control_fd)
        mode=os.stat(name,dir_fd=control_fd,follow_symlinks=False)
        if not stat.S_ISSOCK(mode.st_mode) or (mode.st_uid,mode.st_gid,stat.S_IMODE(mode.st_mode))!=(0,2000,0o660):
            raise PermissionError("PAPER_OPERATIONAL_LISTENER_MODE_REFUSED")
        listener.listen(1)
        listener.settimeout(10)
        return listener
    except BaseException:
        listener.close()
        raise


def _operational_peer(captured, current, *, expected_cid, expected_image, expected_pid,
                      expected_start_ticks, expected_mount, expected_ledger, expected_writer):
    """Strict host-side predicate over fresh daemon/procfs attestations.

    The caller opens a pidfd on the SO_PEERCRED PID and keeps it open across
    both observations; any exit/race refuses even if the PID recurs.
    """
    if (type(expected_cid) is not str or CID.fullmatch(expected_cid) is None
            or type(expected_pid) is not int or expected_pid<=1
            or type(expected_start_ticks) is not int or expected_start_ticks<=0
            or type(expected_image) is not str or re.fullmatch(r"sha256:[a-f0-9]{64}",expected_image) is None
            or not all(type(i) is tuple and len(i)==2 and all(type(n) is int and n>0 for n in i)
                       for i in (expected_mount,expected_ledger,expected_writer))
            or expected_ledger==expected_writer):
        raise ValueError("PAPER_OPERATIONAL_PEER_SCOPE_REFUSED")
    known={"cid","image","host_pid","start_ticks","cgroup","mount","ledger","writer","pidfd_alive"}
    if (type(captured) is not dict or type(current) is not dict or
            set(captured)!=known or set(current)!=known or captured!=current or
            current["pidfd_alive"] is not True or current["cid"]!=expected_cid or
            current["image"]!=expected_image or type(current["host_pid"]) is not int or
            current["host_pid"]!=expected_pid or type(current["start_ticks"]) is not int or
            current["start_ticks"]!=expected_start_ticks or current["mount"]!=expected_mount or
            current["ledger"]!=expected_ledger or current["writer"]!=expected_writer or
            type(current["cgroup"]) is not str or not any(part in
                (expected_cid,f"docker-{expected_cid}.scope") for part in current["cgroup"].split("/"))):
        raise ValueError("PAPER_OPERATIONAL_PEER_IDENTITY_REFUSED")
    return expected_pid


def _operational_fence(reservation_fd, writer_fd, expected_writer, *, owner,
                       verify_and_consume, begin_and_readback, read_writer_owner):
    """Host-internal lifecycle primitive; not a CLI, grant, or Docker callback.

    The installed supervisor must exclusively own the non-rollback reservation
    file. The application must take the same canonical writer inode before
    native startup readback; holder/ledger/pending/backup evidence is verified
    and consumed by the trusted installed hook while the old writer is fenced.
    """
    outer, writer = os.fstat(reservation_fd), os.fstat(writer_fd)
    def identity(info):
        return info.st_dev, info.st_ino
    if (not stat.S_ISREG(outer.st_mode) or not stat.S_ISREG(writer.st_mode)
            or outer.st_uid!=owner or outer.st_nlink!=1 or writer.st_nlink!=1
            or stat.S_IMODE(outer.st_mode)!=0o600 or stat.S_IMODE(writer.st_mode)!=0o600
            or identity(outer)==identity(writer) or identity(writer)!=expected_writer):
        raise ValueError("PAPER_OPERATIONAL_FENCE_IDENTITY_REFUSED")
    fcntl.flock(reservation_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    try:
        fcntl.flock(writer_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            if verify_and_consume() is not True:
                raise ValueError("PAPER_OPERATIONAL_CLAIM_NOT_VERIFIED")
        finally:
            fcntl.flock(writer_fd,fcntl.LOCK_UN)
        successor_pid = begin_and_readback()
        if type(successor_pid) is not int or successor_pid < 2:
            # An already consumed claim is not rolled back or reused.
            raise RuntimeError("PAPER_OPERATIONAL_NATIVE_HANDOFF_NOT_VERIFIED")
        try:
            fcntl.flock(writer_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            if read_writer_owner(writer, successor_pid) != successor_pid:
                raise RuntimeError("PAPER_OPERATIONAL_NATIVE_WRITER_MISMATCH")
        else:
            fcntl.flock(writer_fd,fcntl.LOCK_UN)
            raise RuntimeError("PAPER_OPERATIONAL_NATIVE_WRITER_MISSING")
    finally:
        fcntl.flock(reservation_fd,fcntl.LOCK_UN)


def _account_start_refused():
    return PermissionError("PAPER_SUPERVISOR_ACCOUNT_RESERVATION_PENDING")


def _owner_stat(directory_fd,name):
    try:
        return os.stat(name,dir_fd=directory_fd,follow_symlinks=False)
    except FileNotFoundError:
        return None


def _refuse_control_transition(authority_fd):
    if any(_owner_stat(authority_fd,name) is not None for name in
           ("account-reservation.json","account-transition.lock","account-transition.hold")):
        raise _account_start_refused()


@contextmanager
def _ordinary_root_account_reservation(authority_fd,state_dir_fd,writer_fd):
    """Owner registry and native RO mount must refer to the same control inode."""
    if os.geteuid()!=0:
        raise _account_start_refused()
    state=os.fstat(state_dir_fd)
    if not stat.S_ISDIR(state.st_mode):
        raise _account_start_refused()
    key=f"{state.st_dev:x}-{state.st_ino:x}"
    root=os.open(INSTALL_PATH,DIR_FLAGS)
    try:
        top=os.fstat(root)
        if not stat.S_ISDIR(top.st_mode) or top.st_uid!=0 or top.st_mode&0o022:
            raise _account_start_refused()
        try:
            registry=os.open("operational-account-holds",DIR_FLAGS,dir_fd=root)
        except FileNotFoundError:
            # Only the pre-existing initial-fresh / verified-refused start can
            # reach this compatibility path. It is not operational authority.
            def check_unconfigured():
                _refuse_control_transition(authority_fd)
                if (not os.path.samestat(top,INSTALL_PATH.lstat())
                        or _owner_stat(root,"operational-account-holds") is not None):
                    raise _account_start_refused()
            check_unconfigured()
            yield check_unconfigured
            return
        try:
            parent=os.fstat(registry)
            if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=0 or stat.S_IMODE(parent.st_mode)!=0o700:
                raise _account_start_refused()
            account=os.open(key,DIR_FLAGS,dir_fd=registry)
            try:
                control=os.fstat(account)
                writer=os.fstat(writer_fd)
                if (not stat.S_ISDIR(control.st_mode)
                        or (control.st_uid,control.st_gid,stat.S_IMODE(control.st_mode))!=(0,2000,0o750)
                        or not os.path.samestat(control,os.fstat(authority_fd))
                        or not stat.S_ISREG(writer.st_mode) or writer.st_nlink!=1
                        or (writer.st_uid,writer.st_gid,stat.S_IMODE(writer.st_mode))!=(1000,2000,0o600)
                        or not os.path.samestat(writer,os.stat("c11-paper.writer.lock",
                            dir_fd=state_dir_fd,follow_symlinks=False))):
                    raise _account_start_refused()
                flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC
                def read_owner_file(directory,name,uid,gid,mode,limit):
                    fd=os.open(name,flags,dir_fd=directory)
                    try:
                        a=os.fstat(fd); raw=os.pread(fd,limit+1,0); b=os.fstat(fd)
                        if (not stat.S_ISREG(a.st_mode) or a.st_nlink!=1 or not 1<=a.st_size<=limit
                                or (a.st_uid,a.st_gid,stat.S_IMODE(a.st_mode))!=(uid,gid,mode)
                                or len(raw)!=a.st_size or (a.st_mtime_ns,a.st_ctime_ns,a.st_size)!=
                                   (b.st_mtime_ns,b.st_ctime_ns,b.st_size)
                                or not os.path.samestat(a,os.stat(name,dir_fd=directory,follow_symlinks=False))):
                            raise _account_start_refused()
                        return raw
                    finally:
                        os.close(fd)
                name="account-transition.lock"
                fd=os.open(name,flags,dir_fd=account)
                try:
                    expected=os.fstat(fd)
                    if (not stat.S_ISREG(expected.st_mode) or expected.st_nlink!=1 or expected.st_size!=0
                            or (expected.st_uid,expected.st_gid,stat.S_IMODE(expected.st_mode))!=(0,2000,0o440)):
                        raise _account_start_refused()
                    def identity(st):
                        return [st.st_dev,st.st_ino]
                    scope=dict(schema="C11_SHARED_ACCOUNT_RESERVATION_V1",control=identity(control),
                               state=identity(state),reservation=identity(expected),writer=identity(writer))
                    profile=json.dumps(scope,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
                    pin=sha256(profile).hexdigest().encode()
                    def check():
                        if (not os.path.samestat(top,INSTALL_PATH.lstat())
                                or not os.path.samestat(parent,os.stat("operational-account-holds",
                                      dir_fd=root,follow_symlinks=False))
                                or not os.path.samestat(control,os.stat(key,dir_fd=registry,follow_symlinks=False))
                                or not os.path.samestat(control,os.fstat(authority_fd))
                                or not os.path.samestat(expected,os.stat(name,dir_fd=account,follow_symlinks=False))
                                or not os.path.samestat(expected,os.stat(name,dir_fd=authority_fd,follow_symlinks=False))
                                or not os.path.samestat(state,os.fstat(state_dir_fd))
                                or not os.path.samestat(writer,os.stat("c11-paper.writer.lock",
                                      dir_fd=state_dir_fd,follow_symlinks=False))
                                or _owner_stat(account,"account-transition.hold") is not None
                                or read_owner_file(registry,key+".sha256",0,0,0o600,64)!=pin
                                or read_owner_file(account,"account-reservation.json",0,2000,0o440,2048)!=profile):
                            raise _account_start_refused()
                    check()
                    try:
                        fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
                    except BlockingIOError as error:
                        raise _account_start_refused() from error
                    check()
                    yield check
                finally:
                    os.close(fd)
            finally:
                os.close(account)
        finally:
            os.close(registry)
    finally:
        os.close(root)


def start_verified_fresh_container(*, install, container_id, state_volume, authority_volume,
                                   state_dir_fd, writer_fd, authority_fd, publisher_fd,
                                   backend=_call, prior_container_id=None, constructor_refusal=False):
    with _ordinary_root_account_reservation(authority_fd,state_dir_fd,writer_fd) as recheck:
        def admitted_backend(argv, **kwargs):
            if argv==("start",container_id):
                recheck()
                answer=backend(argv,**kwargs)
                recheck()
                return answer
            return backend(argv,**kwargs)
        return _start_verified_fresh_container(install=install,container_id=container_id,
            state_volume=state_volume,authority_volume=authority_volume,state_dir_fd=state_dir_fd,
            writer_fd=writer_fd,authority_fd=authority_fd,publisher_fd=publisher_fd,
            backend=admitted_backend,prior_container_id=prior_container_id,
            constructor_refusal=constructor_refusal)


def _start_verified_fresh_container(*, install, container_id, state_volume, authority_volume,
                                   state_dir_fd, writer_fd, authority_fd, publisher_fd,
                                   backend=_call, prior_container_id=None, constructor_refusal=False):
    """Create the protected epoch automatically, then start only this CID.

    The installed supervisor owns separate fresh volumes it just created,
    pinned pristine native state, and read-only public publication FD. Before
    Docker start, compare the actual stopped OCI config and recheck the
    publication. Return a start receipt, not proof that native startup passed.
    """
    if constructor_refusal and prior_container_id is None:
        raise ValueError("PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
    if (os.geteuid()!=0 or type(install) is not Installed
            or type(container_id) is not str or not CID.fullmatch(container_id)
            or type(install.profile_sha256) is not str or not HEX.fullmatch(install.profile_sha256)
            or sha256(install.profile_json).hexdigest()!=install.profile_sha256):
        raise PermissionError("PAPER_SUPERVISOR_INSTALL_REFUSED")
    profile=json.loads(install.profile_json)
    if not isinstance(profile,dict):
        raise PermissionError("PAPER_SUPERVISOR_INSTALL_REFUSED")
    def inspect():
        current=_listing(backend(("inspect","--type","container",container_id)),
                         "PAPER_SUPERVISOR_INSPECT_REFUSED")
        if (current.get("Id")!=container_id or current["Config"].get("Labels",{}).get(
            "com.c11.paper-supervisor.install-sha256")!=install.profile_sha256):
            raise ValueError("PAPER_SUPERVISOR_INSPECT_REFUSED")
        verify_created_scope(current,installed_image=install.worker_image,fresh_volume=state_volume,
            public_network=install.public_network,installed_environment_sha256=install.environment_sha256,
            directory_fd=state_dir_fd,writer_fd=writer_fd,authority_fd=authority_fd,
            authority_volume=authority_volume)
        source,=(row for row in current["Mounts"] if row["Destination"]=="/oi20-docker-publication")
        with ExitStack() as resources:
            def hold(fd):
                resources.callback(os.close,fd)
                return fd
            root=hold(os.open(source["Source"],DIR_FLAGS))
            pub=hold(os.open("published",DIR_FLAGS,dir_fd=root))
            a,b=os.fstat(root),os.fstat(pub)
            if ([a.st_dev,a.st_ino,b.st_dev,b.st_ino]!=profile.get("public_mount")
                    or install.publisher_relative_path!=PUBLIC_PATH
                    or not os.path.samestat(os.fstat(publisher_fd),
                       os.stat("latest.json",dir_fd=pub,follow_symlinks=False))):
                raise ValueError("PAPER_SUPERVISOR_PUBLICATION_MOUNT_REFUSED")
        return current
    def observation():
        file=os.fstat(publisher_fd)
        before=(file.st_dev,file.st_ino,file.st_ctime_ns,file.st_size)
        if (fcntl.fcntl(publisher_fd,fcntl.F_GETFL)&os.O_ACCMODE!=os.O_RDONLY
                or not stat.S_ISREG(file.st_mode) or stat.S_IMODE(file.st_mode)!=0o440
                or (file.st_uid,file.st_gid)!=(501,2000) or file.st_nlink!=1
                or not 1<=file.st_size<=128*1024):
            raise ValueError("PAPER_SUPERVISOR_PUBLICATION_REFUSED")
        data=os.pread(publisher_fd,file.st_size+1,0)
        current=os.fstat(publisher_fd)
        if not len(data)==file.st_size or before!=(current.st_dev,current.st_ino,current.st_ctime_ns,current.st_size):
            raise ValueError("PAPER_SUPERVISOR_PUBLICATION_REFUSED")
        return fresh_a1_header(data,publisher_image=install.publisher_image,
                               volume_name=install.publisher_volume,relative_path=install.publisher_relative_path)
    # Use only one exact container and its held state lease. If anything
    # fails after issuing its permit, there is no implicit restart or retry.
    current=inspect()
    refreshed_fd=None
    try:
        successor=None
        if prior_container_id is not None:
            if not CID.fullmatch(prior_container_id) or prior_container_id==container_id:
                raise ValueError("PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
            from .a1_supervisor_successor import check_retired_sandbox,preserve_predecessor,scope_mounts
            prior=_listing(backend(("inspect","--type","container",prior_container_id)),
                           "PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
            if prior.get("Id")!=prior_container_id:
                raise ValueError("PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
            old_control,_=scope_mounts(prior,current)
            oldfd=os.open(old_control["Source"],DIR_FLAGS)
            try:
                def confirm(archived):
                    live_previous=_listing(backend(("inspect","--type","container",prior_container_id)),
                                           "PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
                    logs=backend(("logs","--tail","40",prior_container_id), merge_stderr=True)
                    return check_retired_sandbox(authority_fd=authority_fd,predecessor_authority_fd=oldfd,
                            state_fd=state_dir_fd,writer_fd=writer_fd,profile=profile,previous=live_previous,
                            candidate=current,logs=logs,archived=archived,constructor=constructor_refusal)
                archived=_archived_constructor_control(authority_fd,constructor_refusal)
                successor=confirm(archived)
                result=backend(classifier_probe_argv(install.worker_image,authority_volume,constructor=constructor_refusal))
                if b"C11_PREISSUE_CLASSIFIER_PASS" not in result.splitlines() or confirm(archived)!=successor:
                    raise ValueError("PAPER_SUPERVISOR_CLASSIFIER_PROBE_REFUSED")
                if not archived:
                    preserve_predecessor(authority_fd=authority_fd,predecessor_authority_fd=oldfd,
                                         state_fd=state_dir_fd,checked=successor)
                if confirm(True)!=successor:
                    raise ValueError("PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
            finally:os.close(oldfd)
        if constructor_refusal:
            source,=(slot for slot in current["Mounts"] if slot["Destination"]=="/oi20-docker-publication")
            refreshed_fd=_open_current_publication(source["Source"],profile["public_mount"],
                                                  install.publisher_relative_path)
            publisher_fd=refreshed_fd
            # Still compare exact stopped candidate, writer, and active public
            # mount before minting. Never refresh after creating the permit.
            inspect()
        floor=observation()
        receipt=create_epoch_permit(authority_fd=authority_fd,fresh_state_fd=state_dir_fd,
            installed_profile=profile,installed_pin=install.profile_sha256,generation_floor=floor,
            authenticated_successor=successor)
        inspect()
        if observation()!=floor:
            raise ValueError("PAPER_SUPERVISOR_PUBLICATION_RACE")
    finally:
        # Native PaperState in this container is the sole actor who can
        # reacquire this canonical lease and consume the registration.
        fcntl.flock(writer_fd,fcntl.LOCK_UN)
        if refreshed_fd is not None:os.close(refreshed_fd)
    returned=backend(("start",container_id)).decode("ascii").strip()
    if returned!=container_id:
        raise RuntimeError("PAPER_SUPERVISOR_START_READBACK_REFUSED")
    return dict(state=NATIVE_READY,container=container_id,permit_sha256=receipt)



def _read_installed():
    """Immutable one-time owner profile; no CLI path or environment override."""
    root=os.open(INSTALL_PATH,DIR_FLAGS)
    try:
        info=os.fstat(root)
        if info.st_uid!=0 or info.st_mode&0o022:
            raise PermissionError("PAPER_SUPERVISOR_INSTALL_REFUSED")
        fd=os.open("installed.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=root)
        with os.fdopen(fd,"rb") as stream:
            st=os.fstat(stream.fileno())
            raw=stream.read(16385)
            if (not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022
                    or st.st_nlink!=1 or len(raw)!=st.st_size or len(raw)>16384
                    or not os.path.samestat(st,os.stat("installed.json",dir_fd=root,follow_symlinks=False))):
                raise PermissionError("PAPER_SUPERVISOR_INSTALL_REFUSED")
    finally:
        os.close(root)
    content=json.loads(raw)
    profile=json.dumps(content.pop("profile"),sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    return Installed(profile_json=profile,**content)


def _select_unique_stopped(runtime):
    if type(runtime.profile_sha256) is not str or not HEX.fullmatch(runtime.profile_sha256):
        raise ValueError("PAPER_SUPERVISOR_INSTALL_REFUSED")
    candidates=_call(("ps","--all","--no-trunc","--filter","status=created","--filter",
        "label=com.c11.paper-supervisor.install-sha256="+runtime.profile_sha256,
        "--format","{{.ID}}")).decode("ascii").splitlines()
    if len(candidates)!=1 or not CID.fullmatch(candidates[0]):
        raise ValueError("PAPER_SUPERVISOR_NEEDS_EXACTLY_ONE_FRESH_CANDIDATE")
    return candidates[0]


def main(argv):
    """Start a freshly created stopped OCI supplied only by the installed supervisor."""
    try:
        prior=None
        constructor=False
        if len(argv)==3 and argv[0] in ("--first-refused-successor","--constructor-refused-continuation"):
            constructor=argv[0]=="--constructor-refused-continuation"
            prior=argv[1]
            if not CID.fullmatch(prior):
                raise ValueError("PAPER_SUPERVISOR_SUCCESSOR_REFUSED")
            argv=argv[2:]
        if os.geteuid()!=0 or len(argv)>1 or (argv and not CID.fullmatch(argv[0])):
            raise PermissionError("PAPER_SUPERVISOR_INSTALL_REFUSED")
        runtime=_read_installed()
        selected=_select_unique_stopped(runtime)
        if argv and argv[0]!=selected:
            raise ValueError("PAPER_SUPERVISOR_INSPECT_REFUSED")
        prepared=_listing(_call(("inspect","--type","container",selected)),"PAPER_SUPERVISOR_INSPECT_REFUSED")
        mounts={row["Destination"]:row for row in prepared["Mounts"]}
        if set(mounts)!={"/c11-paper","/oi20-docker-publication","/run/c11-paper-supervisor"}:
            raise PermissionError("PAPER_SUPERVISOR_INSPECT_REFUSED")
        account,authority,publisher=(mounts[key] for key in (
            "/c11-paper","/run/c11-paper-supervisor","/oi20-docker-publication"))
        with ExitStack() as scope:
            def hold(fd):
                scope.callback(os.close,fd)
                return fd
            state=hold(os.open(account["Source"],DIR_FLAGS))
            writer=hold(os.open("c11-paper.writer.lock",os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=state))
            control=hold(os.open(authority["Source"],DIR_FLAGS))
            publish_root=hold(os.open(publisher["Source"],DIR_FLAGS))
            published=hold(os.open("published",DIR_FLAGS,dir_fd=publish_root))
            snapshot=hold(os.open("latest.json",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,
                                  dir_fd=published))
            receipt=start_verified_fresh_container(install=runtime,container_id=selected,
                    state_volume=account["Name"],authority_volume=authority["Name"],state_dir_fd=state,
                    writer_fd=writer,authority_fd=control,publisher_fd=snapshot,prior_container_id=prior,
                    constructor_refusal=constructor)
            print(json.dumps(receipt,sort_keys=True))
    except (KeyError,TypeError,ValueError,OSError,RuntimeError,subprocess.SubprocessError):
        print("PAPER_SUPERVISOR_REFUSED",file=sys.stderr)
        return 2
    return 0


if __name__=="__main__":
    raise SystemExit(main(sys.argv[1:]))
