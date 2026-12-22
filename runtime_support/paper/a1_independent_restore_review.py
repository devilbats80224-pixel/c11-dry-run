"""Verify independently restored native paper files under an existing writer fence.

No writer lock is taken here, and no backup/database is created or overwritten.
The protected owner caller must already hold the exact canonical writer OFD.
Only native aggregate data and digests leave this process.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat

NAMES=("trades.c11.paper.sqlite","intents.sqlite")
DENIED="PAPER_OWNER_ENROLLMENT_RESTORE_REFUSED"


def require(ok):
    if not ok:
        raise PermissionError(DENIED)


def identity(p):
    s=p.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink==1)
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns


def _source_read(path):
    """Only verified rollback or fully present WAL layouts; no sidecar creation."""
    before=identity(path)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        f=os.fstat(fd)
        require((f.st_dev,f.st_ino,f.st_size,f.st_mtime_ns,f.st_ctime_ns)==before)
        head=os.read(fd,100)
    finally:
        os.close(fd)
    require(len(head)==100 and head[:16]==b"SQLite format 3\0" and head[18:20] in (b"\x01\x01",b"\x02\x02"))
    items={path:before}
    require(not os.path.lexists(str(path)+"-journal"))
    for suffix in ("-wal","-shm"):
        side=Path(str(path)+suffix)
        if head[18]==2:
            items[side]=identity(side)
            require(items[side][2]>=32)
        else:
            require(not os.path.lexists(side))
    db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.3)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        require(db.execute("PRAGMA quick_check(1)").fetchone()==("ok",))
        h=hashlib.sha256()
        for statement in db.iterdump():
            h.update(statement.encode("utf-8")+b"\n")
        if path.name==NAMES[0]:
            held,bad=db.execute("SELECT count(CASE WHEN is_open=1 THEN 1 END),"
                              "count(CASE WHEN typeof(is_open)!='integer' OR is_open NOT IN (0,1) THEN 1 END) FROM trades").fetchone()
            pending,unknown=db.execute("SELECT count(CASE WHEN ft_is_open=1 THEN 1 END),"
                       "count(CASE WHEN typeof(ft_is_open)!='integer' OR ft_is_open NOT IN (0,1) THEN 1 END) FROM orders").fetchone()
            require(bad==unknown==pending==0)
            counts={"held":held}
        else:
            counts={}
            for label,query in {
                "pending":"SELECT count(*) FROM intents WHERE ref IS NULL OR ref='' OR typeof(ref)!='text' OR kind IS NULL OR kind NOT IN ('entry','trim')",
                "precommit":"SELECT count(*) FROM c11_paper_buy_precommit",
                "exit":"SELECT count(*) FROM c11_route_exit WHERE ref IS NULL OR ref='' OR typeof(ref)!='text'",
                "active_slots":"SELECT count(*) FROM c11_slot_claim WHERE close_ms IS NULL",
            }.items():
                counts[label]=db.execute(query).fetchone()[0]
            require(counts["pending"]==counts["precommit"]==counts["exit"]==0)
        db.rollback()
    finally:
        db.close()
    require(all(identity(p)==old for p,old in items.items()))
    return h.hexdigest(),counts,before[:2]


def _hash_stream(stream):
    h=hashlib.sha256()
    for block in iter(lambda:stream.read(1024*1024),b""):
        h.update(block)
    return h.hexdigest()


def _check_archive(archive,restore,expected_sha):
    import tarfile
    before=identity(archive)
    require(0<before[2]<=2**31)
    fd=os.open(archive,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as handle:
        st=os.fstat(handle.fileno())
        require((st.st_dev,st.st_ino)==before[:2] and _hash_stream(handle)==expected_sha)
        handle.seek(0)
        with tarfile.open(fileobj=handle,mode="r:") as bundle:
            members=bundle.getmembers()
            require([m.name for m in members]==[*NAMES,"RECEIPT.json"]
                    and all(m.isreg() and 0<m.size<=2**31 for m in members)
                    and members[-1].size<=8192)
            for member in members[:-1]:
                dest=restore/member.name
                stamped=identity(dest)
                with bundle.extractfile(member) as data, dest.open("rb") as stored:
                    require(stamped[2]==member.size and _hash_stream(data)==_hash_stream(stored))
                require(identity(dest)==stamped)
    require(identity(archive)==before)


def review_restore(source,restore,*,epoch,archive,archive_sha,expected_live_inodes,require_independent_device=True):
    """Return exact same-epoch logical comparison; no approval or writing."""
    import re
    source,restore=Path(source),Path(restore)
    require(source.is_absolute() and restore.is_absolute() and not os.path.samefile(source,restore)
            and type(epoch) is str and re.fullmatch("[a-f0-9]{32}",epoch) is not None
            and type(archive_sha) is str and re.fullmatch("[a-f0-9]{64}",archive_sha) is not None
            and type(require_independent_device) is bool and type(expected_live_inodes) is dict
            and set(expected_live_inodes)==set(NAMES))
    require(Path(archive).is_absolute())
    if require_independent_device:
        require(all(identity(Path(archive))[0]!=d for d,_ in expected_live_inodes.values()))
    _check_archive(Path(archive),restore,archive_sha)
    originals={};copies={}
    for name in NAMES:
        originals[name]=_source_read(source/name)
        copies[name]=_source_read(restore/name)
        h,counts,ident=originals[name]
        r,copied,id2=copies[name]
        require(ident==expected_live_inodes[name] and h==r and counts==copied and ident!=id2
                and (not require_independent_device or ident[0]!=id2[0]))
    held=originals[NAMES[0]][1]["held"]
    require(held==originals[NAMES[1]][1]["active_slots"])
    row=dict(schema="C11_PAPER_INDEPENDENT_RESTORE_V1",epoch=epoch,
             archive_sha=archive_sha,logical={n:originals[n][0] for n in NAMES},
             source_inodes={n:originals[n][2] for n in NAMES},
             restore_inodes={n:copies[n][2] for n in NAMES},held_count=held,
             activation_authorized=False)
    row["restore_sha"]=hashlib.sha256(json.dumps(row,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return row
