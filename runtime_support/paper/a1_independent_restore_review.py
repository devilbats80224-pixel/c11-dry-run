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
    checked={}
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
                target=os.open(dest,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
                with bundle.extractfile(member) as data, os.fdopen(target,"rb") as stored:
                    require(os.path.samestat(os.fstat(stored.fileno()),dest.lstat()))
                    expected=_hash_stream(data)
                    require(stamped[2]==member.size and expected==_hash_stream(stored))
                checked[member.name]=expected
                require(identity(dest)==stamped)
            with bundle.extractfile(members[-1]) as record:
                body=record.read(8193)
                require(len(body)==members[-1].size)
                attest=json.loads(body)
                require(type(attest) is dict and
                        json.dumps(attest,sort_keys=True,separators=(",",":")).encode()==body and
                        set(attest)=={"schema","epoch","source_inodes","logical_sha256","backup_sha256"}
                        and attest["schema"]=="C11_PAPER_RESTORE_ARCHIVE_V1"
                        and attest["backup_sha256"]==checked)
    require(identity(archive)==before)
    return attest


def _physical_device(dev):
    """Only Linux directly backed block devices, never inferred from st_dev."""
    link=Path("/sys/dev/block")/f"{os.major(dev)}:{os.minor(dev)}"
    real=link.resolve(strict=True)
    if "virtual" in real.parts or "block" not in real.parts:
        raise PermissionError(DENIED)
    disk=real.parent if (real/"partition").is_file() else real
    if disk.parent.name!="block" or (disk/"slaves").is_dir() and any((disk/"slaves").iterdir()):
        raise PermissionError(DENIED)
    dev_text=(disk/"dev").read_text().strip().split(":")
    require(len(dev_text)==2 and all(x.isascii() and x.isdecimal() for x in dev_text))
    return disk.stat().st_ino,tuple(int(x) for x in dev_text)


def review_restore(source,restore,*,epoch,archive,archive_sha,expected_live_inodes):
    return _review_restore(source,restore,epoch=epoch,archive=archive,archive_sha=archive_sha,
                           expected_live_inodes=expected_live_inodes,require_independent_device=True)


def _review_restore(source,restore,*,epoch,archive,archive_sha,expected_live_inodes,require_independent_device):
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
        original_disks={_physical_device(d) for d,_ in expected_live_inodes.values()}
        backup_disk=_physical_device(identity(Path(archive))[0])
        require(backup_disk not in original_disks and backup_disk==_physical_device(restore.stat().st_dev))
    archive_receipt=_check_archive(Path(archive),restore,archive_sha)
    require(archive_receipt["epoch"]==epoch and archive_receipt["source_inodes"]=={n:list(expected_live_inodes[n]) for n in NAMES})
    originals={};copies={}
    for name in NAMES:
        originals[name]=_source_read(source/name)
        copies[name]=_source_read(restore/name)
        h,counts,ident=originals[name]
        r,copied,id2=copies[name]
        require(ident==expected_live_inodes[name] and h==r and counts==copied and ident!=id2
                and (not require_independent_device or ident[0]!=id2[0]))
    require(archive_receipt["logical_sha256"]=={n:originals[n][0] for n in NAMES})
    held=originals[NAMES[0]][1]["held"]
    require(held==originals[NAMES[1]][1]["active_slots"])
    row=dict(schema="C11_PAPER_INDEPENDENT_RESTORE_V1",epoch=epoch,
             archive_sha=archive_sha,logical={n:originals[n][0] for n in NAMES},
             source_inodes={n:originals[n][2] for n in NAMES},
             restore_inodes={n:copies[n][2] for n in NAMES},held_count=held,
             activation_authorized=False)
    row["restore_sha"]=hashlib.sha256(json.dumps(row,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return row


def bind_external_restore(source_receipt,owner_verified_external,*,protected_volume_uuid,approved_receipt_sha):
    """Combine independently verified host source and owner USB restore proofs.

    Only the prior approved owner reader may pass the external receipt/digest;
    a hash here does not establish device, owner, network, or release trust.
    """
    import re
    src_fields={"epoch","archive_sha","source_inodes","logical_sha256","held_count"}
    ext_fields=src_fields|{"schema","volume_uuid","held_count","activation_authorized","external_restore_sha"}
    require(type(source_receipt) is dict and set(source_receipt)==src_fields
            and type(owner_verified_external) is dict and set(owner_verified_external)==ext_fields
            and owner_verified_external["schema"]=="C11_OWNER_EXTERNAL_RESTORE_PROOF_V1"
            and type(source_receipt["epoch"]) is str and re.fullmatch(r"[0-9a-f]{32}",source_receipt["epoch"])
            and type(source_receipt["archive_sha"]) is str and re.fullmatch(r"[0-9a-f]{64}",source_receipt["archive_sha"])
            and type(source_receipt["source_inodes"]) is dict and set(source_receipt["source_inodes"])==set(NAMES)
            and all(type(v) is list and len(v)==2 and all(type(n) is int and n>=0 for n in v) and v[1]>0
                    for v in source_receipt["source_inodes"].values())
            and type(source_receipt["logical_sha256"]) is dict and set(source_receipt["logical_sha256"])==set(NAMES)
            and all(type(v) is str and re.fullmatch(r"[0-9a-f]{64}",v)
                    for v in source_receipt["logical_sha256"].values())
            and type(source_receipt["held_count"]) is int
            and type(owner_verified_external["held_count"]) is int
            and owner_verified_external["held_count"]>=0
            and owner_verified_external["activation_authorized"] is False
            and type(protected_volume_uuid) is str and re.fullmatch(
                r"[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}",protected_volume_uuid)
            and owner_verified_external["volume_uuid"]==protected_volume_uuid
            and all(owner_verified_external[k]==source_receipt[k] for k in src_fields))
    ext={k:v for k,v in owner_verified_external.items() if k!="external_restore_sha"}
    dig=hashlib.sha256(json.dumps(ext,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    require(dig==approved_receipt_sha==owner_verified_external["external_restore_sha"])
    return dict(epoch=source_receipt["epoch"],protected_restore_proof_sha=dig,activation_authorized=False)
