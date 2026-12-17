"""Non-activating admission for a first refused fresh paper epoch successor."""
from dataclasses import dataclass
from hashlib import sha256
import ctypes
import json
import os
from pathlib import Path
import re
import stat
import time
from urllib.parse import quote

import sqlite3

DENIED = 'PAPER_SUPERVISOR_SUCCESSOR_REFUSED'
HEX = re.compile(r"[a-f0-9]{64}", re.ASCII)
FAILURE = 'PAPER_STARTUP_REFUSED_OPEN_AUTHENTIC_SOURCE_OTHER_STARTUP_ERROR'
ENTRY = ["python","-B","/opt/c11_owned_modules/release_stage.py"]
MARKER = "c11-supervisor-fresh.consumed"
KINDS = ("trades.c11.paper.sqlite","observer-native-owned-v1.sqlite","c11-paper.writer.lock")


@dataclass(frozen=True)
class CheckedSuccessor:
    authority: tuple
    state: tuple
    files: tuple
    prior_grant: str
    prior_marker: str
    prior_container: str
    prior_status: str

    def proof(self):
        return dict(grant=self.prior_grant,marker=self.prior_marker,
                    container=self.prior_container,status=self.prior_status)


def canonical(doc):
    return json.dumps(doc,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()


def _stat(directory, name, uid, gid, mode):
    obj=os.stat(name,dir_fd=directory,follow_symlinks=False)
    if (not stat.S_ISREG(obj.st_mode) or obj.st_nlink!=1 or
            (obj.st_uid,obj.st_gid,stat.S_IMODE(obj.st_mode))!=(uid,gid,mode)):
        raise ValueError(DENIED)
    return obj


def _read(directory, name, owner, limit):
    expected=_stat(directory,name,*owner)
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,dir_fd=directory)
    with os.fdopen(fd,"rb") as f:
        current=os.fstat(f.fileno())
        raw=f.read(limit+1)
        after=os.fstat(f.fileno())
    key=lambda s:(s.st_dev,s.st_ino,s.st_mode,s.st_mtime_ns,s.st_ctime_ns,s.st_size)
    if not (key(expected)==key(current)==key(after) and len(raw)==expected.st_size<=limit):
        raise ValueError(DENIED)
    doc=json.loads(raw)
    return doc,raw


def validate_source_receipt(prior, candidate, logs):
    """Exact old production path exited at authentic source before native actions."""
    state=prior.get("State",{})
    target=candidate.get("State",{})
    if (not all(type(record.get("Id")) is str and HEX.fullmatch(record["Id"]) for record in (prior,candidate))
            or prior["Id"]==candidate["Id"] or state.get("Running") is not False
            or state.get("Status")!="exited" or state.get("ExitCode")!=2 or state.get("Pid")!=0
            or not isinstance(state.get("FinishedAt"),str) or state["FinishedAt"].startswith("0001-")
            or target.get("Status")!="created" or target.get("Running") is not False
            or prior.get("Config",{}).get("Entrypoint")!=ENTRY
            or prior.get("Config",{}).get("User")!="1000:2000"
            or prior.get("Config",{}).get("Env")!=candidate.get("Config",{}).get("Env")
            or prior.get("HostConfig")!=candidate.get("HostConfig")
            or prior.get("Mounts")!=candidate.get("Mounts")):
        raise ValueError(DENIED)
    statuses=[]
    for line in logs.splitlines():
        if not line.startswith(b'{"schema":"c11-reviewed-startup-info-v1","state":'):
            continue
        doc=json.loads(line)
        if set(doc)!={"schema","state"} or type(doc["state"]) is not str:
            raise ValueError(DENIED)
        statuses.append(doc["state"])
    if (statuses[:1]!=["VERIFIED_FRESH_REVIEW_ENTERING_EXCLUSIVE_STATE"]
            or statuses[-2:]!=[FAILURE,"PAPER_STARTUP_REFUSED_OR_STOPPED"]
            or not set(statuses)<={"VERIFIED_FRESH_REVIEW_ENTERING_EXCLUSIVE_STATE",FAILURE,
                                   "PAPER_STARTUP_REFUSED_OR_STOPPED"}):
        raise ValueError(DENIED)
    return prior["Id"]


def check_retired_sandbox(*, authority_fd, state_fd, writer_fd, profile, previous, candidate, logs, archived=True):
    """Verify immutable root snapshots and the existing locked empty ledger; no writes."""
    if os.geteuid()!=0:
        raise PermissionError(DENIED)
    actor=_read(authority_fd,"prior-installed-profile.json",(0,2000,0o440),4096)
    if actor[1]!=canonical(actor[0]) or not all(actor[0][key]==profile[key] for key in
            ("installation_id","catalog","public_mount","paper_only")) or profile["paper_only"] is not True:
        raise ValueError(DENIED)
    grant, grant_raw=_read(authority_fd,"prior-consumed-grant.json" if archived else "epoch.json",
                           (0,2000,0o440),4096)
    marker, marker_raw=_read(state_fd,MARKER,(1000,2000,0o600),2048)
    live_status,_=_read(state_fd,"c11-native-owned-startup-status.json",(1000,2000,0o600),2048)
    if archived:
        status,status_raw=_read(authority_fd,"prior-startup-status.json",(0,2000,0o440),2048)
    else:
        status,status_raw=live_status,canonical(live_status)
    if any(r!=canonical(o) for o,r in ((grant,grant_raw),(status,status_raw),(marker,marker_raw))):
        raise ValueError(DENIED)
    container=validate_source_receipt(previous,candidate,logs)
    label="com.c11.paper-supervisor.install-sha256"
    if (previous["Config"].get("Labels",{}).get(label)!=grant.get("install_sha")
            or candidate["Config"].get("Labels",{}).get(label)!=sha256(canonical(profile)).hexdigest()):
        raise ValueError(DENIED)
    st=os.fstat(state_fd); auth=os.fstat(authority_fd)
    state=(st.st_dev,st.st_ino)
    files=tuple((o.st_dev,o.st_ino) for o in (_stat(state_fd,k,1000,2000,0o600) for k in KINDS))
    lock=os.fstat(writer_fd)
    if ((lock.st_dev,lock.st_ino)!=files[2] or auth.st_uid!=0
            or (st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode))!=(1000,2000,0o700)
            or (auth.st_uid,auth.st_gid,stat.S_IMODE(auth.st_mode))!=(0,2000,0o750)
            or (state,*files)!=tuple(tuple(grant[k]) for k in ("state_volume","ledger","archive","writer"))
            or grant.get("schema")!="C11_SUPERVISOR_PURE_EPOCH_V1" or "successor" in grant
            or grant.get("mode")!="FRESH_PAPER_EPOCH_V1" or grant.get("dry_run") is not True
            or type(grant.get("wallet_usdt")) is not int or grant["wallet_usdt"]!=1000
            or grant.get("install_sha")!=sha256(actor[1]).hexdigest()
            or grant["expires_ms"]>time.time_ns()//1_000_000
            or status!=live_status or status.get("phase")!="REFUSED"
            or status.get("code")!="OTHER_STARTUP_ERROR"
            or not grant["issued_ms"]<=marker["at_ms"]<grant["expires_ms"]
            or status["wall_ms"]<marker["at_ms"]
            or type(marker.get("process_start_ticks")) is not int or marker["process_start_ticks"]<=0
            or marker!={"schema":"C11_SUPERVISOR_FRESH_CONSUMED_V1","install":grant["install_sha"],
              "permit":sha256(grant_raw).hexdigest(),"epoch":grant["epoch"],"at_ms":marker["at_ms"],
              "process_start_ticks":marker["process_start_ticks"]}):
        raise ValueError(DENIED)
    expected = {MARKER,"c11-native-owned-startup-status.json","causal-candles.sqlite",
                "docker-observer.sqlite",*KINDS}
    if set(os.listdir(state_fd))!=expected:
        raise ValueError(DENIED)
    for name in (KINDS[0],KINDS[1],"causal-candles.sqlite","docker-observer.sqlite"):
        statement=_stat(state_fd,name,1000,2000,0o600)
        anchor=Path(os.readlink(f"/proc/self/fd/{state_fd}"))/name
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=state_fd)
        with os.fdopen(fd,"rb") as f:
            head=f.read(100)
            if not (os.path.samestat(statement,os.fstat(f.fileno())) and
                    head.startswith(b"SQLite format 3\0") and head[18:20]==bytes((1,1))):
                raise ValueError(DENIED)
        connection=sqlite3.connect(f"file:{quote(str(anchor))}?mode=ro&immutable=1",uri=True)
        try:
            connection.execute("PRAGMA query_only=ON")
            names=[r[0] for r in connection.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND substr(name,1,7)!='sqlite_'")]
            allow={"source_bucket":1} if name in (KINDS[1],"docker-observer.sqlite") else {}
            if not names or any(not re.fullmatch("[a-z_]+",t) and t!="KeyValueStore" and t!="rpd_closed_sample_v2" for t in names):
                raise ValueError(DENIED)
            for table in names:
                if connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()!=(allow.get(table,0),):
                    raise ValueError(DENIED)
        finally:connection.close()
        after=_stat(state_fd,name,1000,2000,0o600)
        if not os.path.samestat(statement,after) or statement.st_mtime_ns!=after.st_mtime_ns:
            raise ValueError(DENIED)
    return CheckedSuccessor((auth.st_dev,auth.st_ino),state,files,
                            sha256(grant_raw).hexdigest(),sha256(marker_raw).hexdigest(),container,
                            sha256(status_raw).hexdigest())


def preserve_predecessor(*, authority_fd, state_fd, checked):
    """Retire only the already-consumed grant, keeping its inode and startup proof."""
    status,_=_read(state_fd,"c11-native-owned-startup-status.json",(1000,2000,0o600),2048)
    canonical_status=canonical(status)
    _,grant=_read(authority_fd,"epoch.json",(0,2000,0o440),4096)
    before=_stat(authority_fd,"epoch.json",0,2000,0o440)
    if (os.geteuid()!=0 or type(checked) is not CheckedSuccessor
            or sha256(canonical_status).hexdigest()!=checked.prior_status
            or sha256(grant).hexdigest()!=checked.prior_grant):
        raise ValueError(DENIED)
    # There is no rename/delete operation on the native marker or any
    # ledger. The separately owned grant moves without replacing an audit.
    libc=ctypes.CDLL("libc.so.6",use_errno=True)
    fd=os.open("prior-startup-status.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|
               os.O_NOFOLLOW|os.O_CLOEXEC,0o440,dir_fd=authority_fd)
    with os.fdopen(fd,"wb") as f:
        os.fchown(f.fileno(),0,2000)
        os.fchmod(f.fileno(),0o440)
        f.write(canonical_status)
        f.flush()
        os.fsync(f.fileno())
    if libc.renameat2(authority_fd,b"epoch.json",authority_fd,b"prior-consumed-grant.json",1):
        raise OSError(ctypes.get_errno(),DENIED)
    after=_stat(authority_fd,"prior-consumed-grant.json",0,2000,0o440)
    if not os.path.samestat(before,after):
        raise ValueError(DENIED)
    os.fsync(authority_fd)
