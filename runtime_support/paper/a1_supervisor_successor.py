"""Non-activating admission for a first refused fresh paper epoch successor."""
from dataclasses import dataclass
from hashlib import sha256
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
CONTROL = "/run/c11-paper-supervisor"


def scope_mounts(prior, candidate):
    """Only the dedicated root-owned, read-only broker/control volume can differ."""
    one={m["Destination"]:m for m in prior["Mounts"]}
    two={m["Destination"]:m for m in candidate["Mounts"]}
    expected={"/c11-paper","/oi20-docker-publication",CONTROL}
    if len(prior["Mounts"])!=3 or len(candidate["Mounts"])!=3 or set(one)!=expected or set(two)!=expected:
        raise ValueError(DENIED)
    old,new=(records.pop(CONTROL) for records in (one,two))
    if (one!=two or old["Name"]==new["Name"] or old["Source"]==new["Source"]
            or any(m["RW"] is not False or m["Type"]!="volume"
                   or not Path(m["Source"]).is_absolute() or not HEX_NAME.fullmatch(m["Name"])
                   for m in (old,new))):
        raise ValueError(DENIED)
    return old,new


HEX_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,62}",re.ASCII)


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


def _host_settings(scope):
    """Docker may serialize OOM-kill enabled as unset/null or explicit false."""
    raw=scope.get("HostConfig")
    if type(raw) is not dict:
        raise ValueError(DENIED)
    settings={k:v for k,v in raw.items() if k!="Mounts"}
    mode=settings.get("OomKillDisable")
    if mode is not None and mode is not False:
        raise ValueError(DENIED)
    settings["OomKillDisable"]=False
    return settings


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
            or _host_settings(prior)!=_host_settings(candidate)):
        raise ValueError(DENIED)
    scope_mounts(prior,candidate)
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


def check_retired_sandbox(*, authority_fd, predecessor_authority_fd, state_fd, writer_fd, profile, previous, candidate, logs, archived=True):
    """Verify immutable root snapshots and the existing locked empty ledger; no writes."""
    if os.geteuid()!=0:
        raise PermissionError(DENIED)
    actor=_read(authority_fd,"prior-installed-profile.json",(0,2000,0o440),4096)
    if actor[1]!=canonical(actor[0]) or not all(actor[0][key]==profile[key] for key in
            ("installation_id","catalog","public_mount","paper_only")) or profile["paper_only"] is not True:
        raise ValueError(DENIED)
    grant, grant_raw=_read(predecessor_authority_fd,"epoch.json",(0,2000,0o440),4096)
    if archived:
        _,archived_grant=_read(authority_fd,"prior-consumed-grant.json",(0,2000,0o440),4096)
        if archived_grant!=grant_raw:
            raise ValueError(DENIED)
    old_control,new_control=scope_mounts(previous,candidate)
    old_dir=os.fstat(predecessor_authority_fd)
    new_dir=os.fstat(authority_fd)
    if (not all(stat.S_ISDIR(o.st_mode) and (o.st_uid,o.st_gid,stat.S_IMODE(o.st_mode))==(0,2000,0o750)
                for o in (old_dir,new_dir))
            or not os.path.samestat(old_dir,Path(old_control["Source"]).lstat())
            or not os.path.samestat(new_dir,Path(new_control["Source"]).lstat())
            or os.path.samestat(old_dir,new_dir)):
        raise ValueError(DENIED)
    persisted={"prior-consumed-grant.json","prior-startup-status.json"} if archived else set()
    if set(os.listdir(authority_fd))!={"prior-installed-profile.json","public-market.sock"}|persisted:
        raise ValueError(DENIED)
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


def preserve_predecessor(*, authority_fd, predecessor_authority_fd, state_fd, checked):
    """Copy verified scope evidence into new control; never touch the original."""
    status,_=_read(state_fd,"c11-native-owned-startup-status.json",(1000,2000,0o600),2048)
    canonical_status=canonical(status)
    _,grant=_read(predecessor_authority_fd,"epoch.json",(0,2000,0o440),4096)
    if (os.geteuid()!=0 or type(checked) is not CheckedSuccessor
            or sha256(canonical_status).hexdigest()!=checked.prior_status
            or sha256(grant).hexdigest()!=checked.prior_grant):
        raise ValueError(DENIED)
    for fixed,raw in (("prior-startup-status.json",canonical_status),("prior-consumed-grant.json",grant)):
        fd=os.open(fixed,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                   0o440,dir_fd=authority_fd)
        with os.fdopen(fd,"wb") as f:
            os.fchown(f.fileno(),0,2000)
            os.fchmod(f.fileno(),0o440)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
    os.fsync(authority_fd)
