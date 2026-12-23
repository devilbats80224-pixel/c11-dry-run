"""Independent receipt for the full ordinary stopped-epoch backup, never launch."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import sqlite3
import stat
import tarfile
import tempfile

from .a1_external_recovery_receiver import _verify_external_directory
from .a1_ordinary_owner_install import NAMES,SIDECARS,HEX32,require,_file_digest
from .a1_ordinary_release_selection import is_hex,_identity


def verify_external_final_archive(destination_fd, *, approved_mount, approved_uuid, epoch, archive_sha):
    """Privately restore all files on actual pre-approved owner recovery media."""
    require(type(epoch) is str and HEX32.fullmatch(epoch) and is_hex(archive_sha))
    root,ident=_verify_external_directory(destination_fd,approved_mount,approved_uuid)
    path=epoch+"-ordinary-final-recovery.tar"
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=destination_fd)
    with os.fdopen(fd,"rb") as stream:
        initial=os.fstat(stream.fileno())
        require(stat.S_ISREG(initial.st_mode) and (initial.st_uid,initial.st_nlink,stat.S_IMODE(initial.st_mode))
                ==(os.geteuid(),1,0o600) and _file_digest(stream)[0]==archive_sha)
        stream.seek(0)
        with tarfile.open(fileobj=stream,mode="r:") as archive,tempfile.TemporaryDirectory(
                prefix="ordinary-final-restore-",dir=root) as temp:
            view=Path(temp)
            nodes=archive.getmembers()
            names={n.name for n in nodes}
            require(len(nodes)==len(names) and names in (NAMES,NAMES|SIDECARS))
            pinned={}
            for node in nodes:
                require(node.isreg() and (node.uid,node.gid,node.mode)==(1000,2000,0o600)
                        and 0<=node.size<=2**30)
                fd=os.open(view/node.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                h=hashlib.sha256()
                with os.fdopen(fd,"wb") as out,archive.extractfile(node) as item:
                    for b in iter(lambda:item.read(1024*1024),b""):
                        h.update(b);out.write(b)
                    out.flush();os.fsync(out.fileno())
                with (view/node.name).open("rb") as copy:
                    require(_file_digest(copy)==(h.hexdigest(),node.size))
                pinned[node.name]=h.hexdigest()
            totals={}
            db_count=0
            for name in sorted(n for n in names if n.endswith(".sqlite")):
                with closing(sqlite3.connect((view/name).as_uri()+"?mode=ro",uri=True,timeout=.3)) as db:
                    db.execute("PRAGMA query_only=ON");db.execute("PRAGMA cache_size=-2048")
                    require(db.execute("PRAGMA quick_check(1)").fetchone()==("ok",))
                    db_count+=1
                    if name=="trades.c11.paper.sqlite":
                        queries={"held":"SELECT count(*) FROM trades WHERE is_open=1",
                            "orders":"SELECT count(*) FROM orders WHERE ft_is_open=1 OR ft_is_open IS NULL OR typeof(ft_is_open)!='integer' OR ft_is_open NOT IN (0,1)"}
                    elif name=="intents.sqlite":
                        queries={"pending":"SELECT count(*) FROM intents WHERE ref IS NULL OR ref='' OR typeof(ref)!='text' OR kind IS NULL OR kind NOT IN ('entry','trim')",
                                 "precommit":"SELECT count(*) FROM c11_paper_buy_precommit",
                                 "unconfirmed_exit":"SELECT count(*) FROM c11_route_exit WHERE ref IS NULL OR ref='' OR typeof(ref)!='text'",
                                 "active_slots":"SELECT count(*) FROM c11_slot_claim WHERE close_ms IS NULL"}
                    else:
                        queries={}
                    totals.update({k:db.execute(q).fetchone()[0] for k,q in queries.items()})
            require(db_count==7 and totals["held"]==totals["active_slots"]
                    and all(totals[k]==0 for k in ("orders","pending","precommit","unconfirmed_exit")))
        require(_identity(os.fstat(stream.fileno()))==_identity(initial)==_identity(
                os.stat(path,dir_fd=destination_fd,follow_symlinks=False)))
    require(_verify_external_directory(destination_fd,approved_mount,approved_uuid)==(root,ident))
    return dict(schema="C11_ORDINARY_OWNER_INDEPENDENT_FINAL_RESTORE_V1",epoch=epoch,archive_sha=archive_sha,
                device_uuid=approved_uuid,files=pinned,database_count=db_count,**totals)


def verify_fenced_critical_copy(stream, scratch_root):
    """Verify a private copy of the fenced TAR; original SQLite is never opened."""
    try:
        return _verify_fenced_critical_copy(stream,scratch_root)
    except (sqlite3.Error,tarfile.TarError):
        require(False)


def _verify_fenced_critical_copy(stream,scratch_root):
    critical={"trades.c11.paper.sqlite","intents.sqlite"}
    with tarfile.open(fileobj=stream,mode="r:") as archive,tempfile.TemporaryDirectory(
            prefix=".fenced-critical-copy-",dir=scratch_root) as tmp:
        view=Path(tmp)
        members=archive.getmembers()
        names={n.name for n in members}
        require(len(members)==len(names) and names in (NAMES,NAMES|SIDECARS))
        for item in members:
            if item.name not in critical|SIDECARS:
                continue
            require(item.isreg() and (item.uid,item.gid,item.mode)==(1000,2000,0o600) and 0<=item.size<=2**30)
            p=view/item.name
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,"wb") as dest,archive.extractfile(item) as src:
                length=0
                for block in iter(lambda:src.read(1024*1024),b""):
                    length+=len(block);dest.write(block)
                require(length==item.size)
                dest.flush();os.fsync(dest.fileno())
        from .a1_ordinary_docker_access import live_paper_quiescence
        # The restored writer-free copy may legitimately have no SQLite WAL
        # sidecars after an orderly last close. SQLite can recover/read only
        # this disposable copy; neither mount nor file resolves to the source.
        for leaf in critical:
            with closing(sqlite3.connect((view/leaf).as_uri()+"?mode=rw",uri=True,timeout=.3)) as db:
                require(db.execute("PRAGMA quick_check(1)").fetchone()==("ok",))
                if db.execute("PRAGMA journal_mode").fetchone()==("wal",):
                    require(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]==0)
                    require(db.execute("PRAGMA journal_mode=DELETE").fetchone()==("delete",))
        result=live_paper_quiescence(view,lambda:None,owner=os.geteuid(),group=os.getegid())
        return result["held"]
