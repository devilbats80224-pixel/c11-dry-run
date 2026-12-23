"""Exact existing ordinary owner, never a generic group-writable Docker grant."""
from pathlib import Path
import os
import re
import stat
import subprocess

from .a1_owner_daemon_inventory import _fixed_cli_daemon, need

NAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}", re.ASCII)
POLICY_KEYS = {"owner", "uid", "gid", "group", "docker_gid"}


def _read_trusted(path):
    with os.fdopen(os.open(path, os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC), "rb") as src:
        info = os.fstat(src.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_uid == info.st_gid == 0 and info.st_nlink == 1
             and not info.st_mode & 0o022 and 0 < info.st_size <= 1_048_576)
        data = src.read(1_048_577)
        after = os.fstat(src.fileno())
        key=lambda x:(x.st_dev,x.st_ino,x.st_mode,x.st_uid,x.st_gid,x.st_nlink,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
        need(len(data) == info.st_size and key(info)==key(after)==key(path.lstat()))
    return data.decode("ascii")


def _getent(table):
    allowed = {"passwd", "group"}
    need(table in allowed)
    p = subprocess.run(("/usr/bin/getent", table), check=True, capture_output=True,
                       timeout=5, env={"PATH":"/usr/bin:/bin", "LC_ALL":"C"})
    need(0 < len(p.stdout) <= 1_048_576)
    return p.stdout.decode("ascii")


def validate_principals(policy, socket_gid, passwd, group, nss, effective):
    need(type(policy) is dict and set(policy)==POLICY_KEYS and
         all(type(policy[k]) is str and NAME.fullmatch(policy[k]) for k in ("owner","group")) and
         all(type(policy[k]) is int and 0 < policy[k] < 2**31 for k in ("uid","gid","docker_gid")) and
         policy["docker_gid"]==socket_gid and policy["gid"]!=socket_gid)
    rules={}
    for line in nss.splitlines():
        name, sep, sources=line.partition(":")
        if sep and name in ("passwd","group"):
            need(name not in rules)
            rules[name]=tuple(sources.partition("#")[0].split())
    need(rules in ({"passwd":("files",),"group":("files",)},
                   {"passwd":("files","systemd"),"group":("files","systemd")}))
    users=[x.split(":") for x in passwd.splitlines()]
    groups=[x.split(":") for x in group.splitlines()]
    need(all(len(x)==7 and x[2].isdigit() and x[3].isdigit() for x in users)
         and all(len(x)==4 and x[2].isdigit() for x in groups))
    owner=[x for x in users if x[0]==policy["owner"] or int(x[2])==policy["uid"]]
    member=[x for x in groups if x[0]==policy["group"] or int(x[2])==socket_gid]
    need(len(owner)==len(member)==1 and owner[0][0]==policy["owner"]
         and (int(owner[0][2]),int(owner[0][3]))==(policy["uid"],policy["gid"])
         and not any(int(x[3])==socket_gid for x in users)
         and member[0][0]==policy["group"] and int(member[0][2])==socket_gid and member[0][3]==policy["owner"])
    need(all(x in (0,policy["uid"]) for x in effective))


def _effective_group_uids(gid):
    hits=[]
    for info in Path("/proc").glob("[0-9]*/status"):
        if not info.parent.name.isascii() or not info.parent.name.isdecimal():
            continue
        try:
            rows=dict(line.split(":",1) for line in info.read_text().splitlines() if ":" in line)
        except (FileNotFoundError, ProcessLookupError):
            continue
        if str(gid) in (rows["Gid"]+" "+rows["Groups"]).split():
            uids=tuple(int(x) for x in rows["Uid"].split())
            need(len(uids)==4)
            hits.extend(uids)
    return tuple(hits)


def require_ordinary_daemon(pid, pin, policy):
    def group_guard(path, observed):
        need(not os.listxattr(path, follow_symlinks=False))
        nss=_read_trusted(Path("/etc/nsswitch.conf"))
        for users,groups in ((_read_trusted(Path("/etc/passwd")),_read_trusted(Path("/etc/group"))),
                             (_getent("passwd"),_getent("group"))):
            validate_principals(policy,observed.st_gid,users,groups,nss,_effective_group_uids(observed.st_gid))
        need(stat.S_IMODE(path.lstat().st_mode)==0o660 and os.path.samestat(observed,path.lstat()))
    return _fixed_cli_daemon(pid,pin,ordinary_group=group_guard)


SOCKET_UNIT=("/lib/systemd/system/docker.socket",{"Listen":"/run/docker.sock (Stream)","Triggers":"docker.service"})
DAEMON_UNIT=("/lib/systemd/system/docker.service",{"TriggeredBy":"docker.socket"})


def _unit_read(host, unit, fixed, values):
    from .a1_ordinary_owner_enroll import host_scheduler_identity
    def read_identity():
        observed=(Path("/proc/1/root")/fixed.lstrip("/")).stat()
        need(stat.S_ISREG(observed.st_mode) and observed.st_uid==observed.st_gid==0 and not observed.st_mode&0o022)
        return (observed.st_dev,observed.st_ino,observed.st_size,observed.st_mtime_ns,observed.st_ctime_ns)
    ident=read_identity()
    expected={"LoadState":"loaded","ActiveState":"active","SubState":"running","FragmentPath":fixed,**values}
    need(host_scheduler_identity()==host)
    raw=subprocess.run(("/usr/bin/nsenter","--mount=/proc/1/ns/mnt","--","/usr/bin/systemctl","show",unit,
                        *("-p"+key for key in sorted(expected)),"--no-pager"),
                        check=True,capture_output=True,timeout=5,env={"PATH":"/usr/bin:/bin","LC_ALL":"C"}).stdout
    need(len(raw)<=8192 and host_scheduler_identity()==host and read_identity()==ident)
    pairs=[line.split("=",1) for line in raw.decode("ascii").splitlines()]
    need(len(pairs)==len(expected) and all(len(x)==2 for x in pairs) and dict(pairs)==expected)
    return ident


def listener_inode(raw):
    matched=[]
    for line in raw.splitlines()[1:]:
        x=line.split()
        if len(x)==8 and x[-1]=="/run/docker.sock" and x[3:6]==["00010000","0001","01"]:
            need(x[6].isascii() and x[6].isdigit() and int(x[6])>0)
            matched.append(int(x[6]))
    need(len(matched)==1)
    return matched[0]


def _held_listener(proc, inode):
    identical=[]
    for f in (proc/"fd").iterdir():
        try:
            if os.readlink(f)==f"socket:[{inode}]":
                s=f.stat()
                need(stat.S_ISSOCK(s.st_mode) and s.st_ino==inode)
                identical.append(f.name)
        except FileNotFoundError:
            continue
    need(len(identical)==1)
    return identical[0]


def _public_activation(pid,pin):
    from .a1_ordinary_owner_enroll import host_scheduler_identity
    from .a1_owner_daemon_inventory import _process
    proc=Path("/proc")
    main,daemon=proc/"1",proc/str(pid)
    host=host_scheduler_identity()
    need(_process(proc,pid)==pin and host[2:4]==pin[3:5])
    socket_path=main/"root/run/docker.sock"
    s=socket_path.lstat()
    need(stat.S_ISSOCK(s.st_mode) and s.st_uid==0 and (s.st_dev,s.st_ino)==pin[-2:])
    for p in (main,daemon):
        rows={k:v.split() for k,v in (x.split(":",1) for x in (p/"status").read_text().splitlines() if ":" in x)}
        need(rows["Uid"]==rows["Gid"]==["0"]*4)
    exe=(daemon/"exe").stat()
    fixed=(main/"root/usr/bin/dockerd").stat()
    need(os.path.samestat(exe,fixed) and fixed.st_uid==fixed.st_gid==0 and not fixed.st_mode&0o022)
    args=(daemon/"cmdline").read_bytes().split(b"\x00")
    need(args[0]==b"/usr/bin/dockerd" and any(args[i:i+2]==[b"-H",b"fd://"] for i in range(len(args)-1)))
    unit=_unit_read(host,"docker.socket",*SOCKET_UNIT)
    service=_unit_read(host,"docker.service",DAEMON_UNIT[0],{**DAEMON_UNIT[1],"MainPID":str(pid)})
    inode=listener_inode((main/"net/unix").read_text())
    handles=(_held_listener(main,inode),_held_listener(daemon,inode))
    need(host_scheduler_identity()==host and _process(proc,pid)==pin and os.path.samestat(s,socket_path.lstat()))
    return (host,unit,service,inode,handles)


def ordinary_snapshot(pins,owner):
    """Allow PID1 only as read-only listener custody on the exact separate Docker daemon."""
    from .a1_owner_daemon_inventory import _installed_snapshot
    need(owner in pins and len(pins)==2)
    public,=set(pins)-{owner}
    authority=_public_activation(public,pins[public])
    def peer_policy(pid,pin):
        if pid==owner:
            return None
        def verify(peer):
            need(pid==public and peer==(1,0,0) and _public_activation(pid,pin)==authority)
        return verify
    result=_installed_snapshot(pins,ordinary_policy=peer_policy)
    need(_public_activation(public,pins[public])==authority)
    return result


def disjoint_public_paper_digest(snapshot, *, owner, namespace_roots, state_chain):
    """Bind only the read-only non-owner census, never a public daemon command."""
    from .a1_owner_daemon_inventory import _path_components,_volume_paths
    from .a1_ordinary_release_selection import canonical,digest
    public,=set(snapshot)-{owner}
    root=namespace_roots[public]
    forbidden=set(state_chain)
    target=state_chain[-1]
    public_rows=[]
    for cid,(status,mounts) in sorted(snapshot[public]["containers"].items()):
        paper=[m for m in mounts if m[2]=="/c11-paper"]
        if not paper:
            continue
        need(len(paper)==1)
        kind,source,_,rw,name=paper[0]
        need(kind=="volume" and name in snapshot[public]["volumes"])
        storage=snapshot[public]["volumes"][name]
        paths=_volume_paths(storage)
        chains=tuple(_path_components(root,p) for p in (source,*paths))
        need(all(c[-1] not in forbidden and target not in c for c in chains))
        public_rows.append((cid,status,rw,name,chains))
    return digest(canonical(public_rows))


def require_private_paper_custody(snapshot, owner, permitted=()):
    live={"created","running","restarting","paused"}
    for cid,(status,mounts) in snapshot[owner]["containers"].items():
        if status in live and any(x[2]=="/c11-paper" for x in mounts):
            need(cid in permitted)


def _live_member(path, *, owner, group):
    f=os.open(path,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        s=os.fstat(f)
        n=path.lstat()
        need(stat.S_ISREG(s.st_mode) and (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode),s.st_nlink)==(owner,group,0o600,1)
             and os.path.samestat(s,n))
        return (s.st_dev,s.st_ino),os.pread(f,100,0)
    finally:
        os.close(f)


def live_paper_quiescence(state, reobserve, *, owner=1000, group=2000):
    """Logical read-only pre-stop snapshot; never substitutes for a fenced final archive."""
    import sqlite3
    need(type(owner) is int and type(group) is int and owner>=0 and group>=0)
    state=Path(state)
    expected=state.lstat()
    need(stat.S_ISDIR(expected.st_mode) and (expected.st_uid,expected.st_gid,stat.S_IMODE(expected.st_mode))==(owner,group,0o700))
    checks=(
        ("trades.c11.paper.sqlite",{
            "held":"SELECT count(*) FROM trades WHERE is_open=1",
            "bad_trades":"SELECT count(*) FROM trades WHERE typeof(is_open)!='integer' OR is_open NOT IN (0,1)",
            "open_orders":"SELECT count(*) FROM orders WHERE typeof(ft_is_open)!='integer' OR ft_is_open NOT IN (0,1) OR ft_is_open=1",
        }),
        ("intents.sqlite",{
            "active_slots":"SELECT count(*) FROM c11_slot_claim WHERE close_ms IS NULL",
            "unconfirmed":"SELECT count(*) FROM intents WHERE ref IS NULL OR ref='' OR typeof(ref)!='text' OR kind IS NULL OR kind NOT IN ('entry','trim')",
            "precommit":"SELECT count(*) FROM c11_paper_buy_precommit",
            "exit":"SELECT count(*) FROM c11_route_exit WHERE ref IS NULL OR ref='' OR typeof(ref)!='text'",
        }),
    )
    def members(path):
        ident,h=_live_member(path,owner=owner,group=group)
        need(len(h)==100 and h[:16]==b"SQLite format 3\x00" and h[18:20] in (b"\x01\x01",b"\x02\x02"))
        sidecars={path:ident}
        need(not os.path.lexists(str(path)+"-journal"))
        for ext in ("-wal","-shm"):
            p=Path(str(path)+ext)
            if h[18]==2:
                entry,head=_live_member(p,owner=owner,group=group)
                need(len(head)>=32)
                sidecars[p]=entry
            else:
                need(not os.path.lexists(p))
        return sidecars
    def scan():
        observed={}
        for leaf,queries in checks:
            path=state/leaf
            before=members(path)
            db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.3)
            try:
                db.execute("PRAGMA query_only=ON")
                need(db.execute("PRAGMA query_only").fetchone()==(1,))
                db.execute("BEGIN")
                observed.update((key,db.execute(query).fetchone()[0]) for key,query in queries.items())
                db.rollback()
            finally:
                db.close()
            need(members(path)==before)
        need(all(type(n) is int and n>=0 for n in observed.values()) and observed["held"]==observed["active_slots"]
             and all(observed[k]==0 for k in ("bad_trades","open_orders","unconfirmed","precommit","exit"))
             and os.path.samestat(expected,state.lstat()))
        return observed
    reobserve()
    first=scan()
    reobserve()
    second=scan()
    reobserve()
    need(first==second)
    return first
