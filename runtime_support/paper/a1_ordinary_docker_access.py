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
