"""Recoverable fixed entrypoint package upgrades; never launch or select a ledger."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

from . import a1_ordinary_release_selection as change
from .a1_ordinary_owner_install import (ENTRY_COMMITTED, ENTRY_PENDING, FENCE, entry_terminal_body,
    require_no_legacy_launch_entry, require_terminal_entry, small_approval)
from .a1_ordinary_docker_access import require_ordinary_daemon

LIVE="ordinary-owner.pyz"
NEXT="ordinary-owner.next.pyz"
REVIEW="ordinary-package-upgrade-review.json"
PREP="ordinary-package-upgrade-preparation.json"
HOLD="ordinary-entry-enrollment-committed.package-hold.json"
INTENT="ordinary-package-upgrade-intent.json"
CURRENT="ordinary-package-current.json"


def _package(root,name):
    try:
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,dir_fd=root)
    except FileNotFoundError:
        return None
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        change.require(stat.S_ISREG(s.st_mode) and (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode),s.st_nlink)
                       ==(0,0,0o444,1) and 0<s.st_size<=2*1024*1024)
        data=f.read(2*1024*1024+1)
        change.require(len(data)==s.st_size and change._identity(s)==change._identity(os.fstat(f.fileno()))
                       ==change._identity(os.stat(name,dir_fd=root,follow_symlinks=False)))
    return [hashlib.sha256(data).hexdigest(),s.st_dev,s.st_ino]


def _current_record(root, fence):
    if not change._named_exists(root,CURRENT):
        return None
    raw,row=small_approval(root,CURRENT)
    change.require(set(row)=={"schema","enrollment_sha","previous","next","review_sha","policy","terminal_inode"} and
                   row["schema"]=="C11_ORDINARY_PACKAGE_UPGRADE_V1" and
                   row["enrollment_sha"]==change.digest(fence) and change.is_hex(row["review_sha"]))
    for v in (row["previous"],row["next"]):
        change.require(type(v) is list and len(v)==3 and change.is_hex(v[0]) and
                       all(type(x) is int and x>0 for x in v[1:]))
    change.require(row["previous"][0]!=row["next"][0] and row["previous"][1:]!=row["next"][1:])
    return raw,row


def _enrollment(root):
    """Reopen the original old-compatible terminal checkpoint, even while hidden."""
    path=HOLD if change._named_exists(root,HOLD) else ENTRY_COMMITTED
    change.require(path!=HOLD or not change._named_exists(root,ENTRY_COMMITTED))
    pending=change._read(root,ENTRY_PENDING)
    fence=change._read(root,FENCE)
    terminal=change._read(root,path)
    change.require(terminal[0]==change.canonical(entry_terminal_body(pending,fence)))
    return fence[0],(terminal[0],terminal[1][:2])


def effective_package(root,fence):
    change.require(not change._named_exists(root,INTENT))
    result=_current_record(root,fence)
    if result is None:
        return json.loads(fence)["package_sha"],None
    raw,row=result
    marker="ordinary-package-committed."+row["next"][0]+".json"
    change.require(change._read(root,marker)[0]==raw)
    os.fsync(root)
    change.require(change._read(root,marker)[0]==raw and _current_record(root,fence)==result and not change._named_exists(root,INTENT)
                   and _package(root,LIVE)==row["next"]
                   and list(change._read(root,ENTRY_COMMITTED)[1][:2])==row["terminal_inode"]
                   and _package(root,"ordinary-owner.previous."+row["previous"][0]+".pyz")==row["previous"])
    return row["next"][0],row["policy"]


def migrate(*,resume=False):
    with change.release_serialization() as (root,lease):
        change.require_clear_selection(root)
        fence,terminal=_enrollment(root)
        require_no_legacy_launch_entry()
        review,plan=small_approval(root,REVIEW)
        change.require(set(plan)=={"schema","enrollment_sha","installed_sha","previous","next","policy","daemon","daemon_pin"}
                       and plan["schema"]=="C11_ORDINARY_OWNER_PACKAGE_REVIEW_V1"
                       and plan["enrollment_sha"]==change.digest(fence)
                       and all(change.is_hex(plan[x]) for x in ("installed_sha","previous","next"))
                       and plan["previous"]!=plan["next"] and type(plan["policy"]) is dict
                       and type(plan["daemon"]) is int and plan["daemon"]>1
                       and type(plan["daemon_pin"]) is list and len(plan["daemon_pin"])==7
                       and all(type(v) is int and v>0 for v in plan["daemon_pin"]))
        require_ordinary_daemon(plan["daemon"],tuple(plan["daemon_pin"]),plan["policy"])
        installed,_=change._read(root,change.PROFILE)
        change.require(change.digest(installed)==plan["installed_sha"] and json.loads(installed)["profile"]["paper_only"] is True)
        previous=_current_record(root,fence)
        old=_package(root,LIVE)
        staged=_package(root,NEXT)
        archive="ordinary-owner.previous."+plan["previous"]+".pyz"
        history="ordinary-package-transition."+plan["previous"]+".json"
        committed="ordinary-package-committed."+plan["next"]+".json"
        if not resume:
            change.require(Path(sys.argv[0])==change.INSTALL/NEXT
                           and not any(change._named_exists(root,n) for n in (PREP,HOLD,INTENT,archive,history,committed))
                           and old is not None and staged is not None and old[0]==plan["previous"]
                           and staged[0]==plan["next"]
                           and (previous[1]["next"]==old and previous[1]["policy"]==plan["policy"] if previous else
                               json.loads(fence)["package_sha"]==old[0]))
            intent=dict(schema="C11_ORDINARY_PACKAGE_UPGRADE_V1",enrollment_sha=plan["enrollment_sha"], previous=old,
                        next=staged,review_sha=change.digest(review),policy=plan["policy"],
                        terminal_inode=list(terminal[1][:2]))
            change._write_new(root,PREP,change.canonical(intent));os.fsync(root)
        if change._named_exists(root,PREP):
            prepared_raw,prepare=small_approval(root,PREP)
            change.require(not change._named_exists(root,INTENT) and old==prepare["previous"]
                           and staged==prepare["next"] and _package(root,archive) is None
                           and prepare["terminal_inode"]==list(terminal[1][:2])
                           and prepare["review_sha"]==change.digest(review) and _enrollment(root)==(fence,terminal))
            lease()
            if not change._named_exists(root,HOLD):
                # Once even the unmodified predecessor can see a durable
                # migration INTENT, its existing admission already fails.
                os.rename(ENTRY_COMMITTED,HOLD,src_dir_fd=root,dst_dir_fd=root);os.fsync(root)
            change.require(_enrollment(root)==(fence,terminal) and change._read(root,PREP)[0]==prepared_raw)
            os.rename(PREP,INTENT,src_dir_fd=root,dst_dir_fd=root);os.fsync(root)
        raw,intent=small_approval(root,INTENT)
        change.require(intent==dict(schema="C11_ORDINARY_PACKAGE_UPGRADE_V1",enrollment_sha=plan["enrollment_sha"],
                       previous=intent["previous"],next=intent["next"],review_sha=change.digest(review),policy=plan["policy"],
                       terminal_inode=list(terminal[1][:2]))
                       and intent["previous"][0]==plan["previous"] and intent["next"][0]==plan["next"])
        def guard():
            lease()
            change.require(change._read(root,REVIEW)[0]==review and change._read(root,INTENT)[0]==raw
                           and change._read(root,change.PROFILE)[0]==installed and _enrollment(root)==(fence,terminal))
            require_no_legacy_launch_entry()
            require_ordinary_daemon(plan["daemon"],tuple(plan["daemon_pin"]),plan["policy"])
        guard()
        if old==intent["previous"]:
            change.require(change._named_exists(root,HOLD) and Path(sys.argv[0])==change.INSTALL/NEXT and staged==intent["next"] and _package(root,archive) is None)
            os.rename(LIVE,archive,src_dir_fd=root,dst_dir_fd=root);os.fsync(root)
            old=None
        change.require(_package(root,archive)==intent["previous"])
        if old is None:
            guard()
            change.require(Path(sys.argv[0])==change.INSTALL/NEXT and _package(root,LIVE) is None and _package(root,NEXT)==intent["next"])
            os.rename(NEXT,LIVE,src_dir_fd=root,dst_dir_fd=root);os.fsync(root)
        else:
            change.require(resume and Path(sys.argv[0])==change.INSTALL/LIVE and old==intent["next"] and staged is None)
        guard()
        change.require(_package(root,LIVE)==intent["next"] and _package(root,archive)==intent["previous"])
        current=_current_record(root,fence)
        if current is not None and current[0]!=raw:
            change.require(current[1]["next"]==intent["previous"] and not change._named_exists(root,history))
            os.rename(CURRENT,history,src_dir_fd=root,dst_dir_fd=root);os.fsync(root)
            current=None
        if current is None:
            change._write_new(root,CURRENT,raw);os.fsync(root)
        else:
            change.require(current[0]==raw)
        guard()
        change.require(_current_record(root,fence)[0]==raw and not change._named_exists(root,committed))
        if change._named_exists(root,HOLD):
            change.require(not change._named_exists(root,ENTRY_COMMITTED))
            os.rename(HOLD,ENTRY_COMMITTED,src_dir_fd=root,dst_dir_fd=root);os.fsync(root)
        change.require(require_terminal_entry(root)==fence and _enrollment(root)==(fence,terminal))
        os.rename(INTENT,committed,src_dir_fd=root,dst_dir_fd=root);os.fsync(root)
        change.require(effective_package(root,fence)==(plan["next"],plan["policy"]))
        return {"package_sha":plan["next"],"legacy_preserved":True,"activation_authorized":False}


def main(argv):
    try:
        change.require(argv in ([],["--resume"]))
        print(json.dumps(migrate(resume=bool(argv)),sort_keys=True));return 0
    except (OSError,RuntimeError,ValueError,TypeError,KeyError):
        print(change.DENIED,file=sys.stderr);return 2
