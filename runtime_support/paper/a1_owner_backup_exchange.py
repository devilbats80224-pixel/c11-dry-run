"""Writer-fenced one-account recovery exchange over the existing owner channel."""
import hashlib
import json
import os
from pathlib import Path
import select
import sqlite3
import time
import stat
import tarfile
from .a1_external_recovery_receiver import FRAME_END
from .a1_independent_restore_review import NAMES, _hash_stream, _source_read, bind_external_restore

DENIED="PAPER_OWNER_BACKUP_EXCHANGE_REFUSED"


def require(ok):
    if not ok:
        raise PermissionError(DENIED)


def canonical(doc):
    return json.dumps(doc,sort_keys=True,separators=(",",":")).encode()


def build_archive(source, approved_staging, *, epoch, lease_fd):
    """Create only the exact two native DB snapshots in a new isolated directory."""
    source=Path(source);tmp=Path(approved_staging)
    ss=source.lstat();ts=tmp.lstat()
    require(source.is_absolute() and tmp.is_absolute() and not os.path.samestat(ss,ts)
            and source not in tmp.parents and stat.S_ISDIR(ts.st_mode)
            and ts.st_uid==os.geteuid() and stat.S_IMODE(ts.st_mode)==0o700 and not list(tmp.iterdir())
            and os.path.samestat(os.fstat(lease_fd),(source/"c11-paper.writer.lock").lstat()))
    original={n:_source_read(source/n) for n in NAMES}
    held=original[NAMES[0]][1]["held"]
    require(held==original[NAMES[1]][1]["active_slots"])
    for n in NAMES:
        p=tmp/n
        fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600);os.close(fd)
        src=sqlite3.connect((source/n).as_uri()+"?mode=ro",uri=True,timeout=.3)
        dst=sqlite3.connect(p)
        try:
            src.execute("PRAGMA query_only=ON")
            src.backup(dst,pages=128)
        finally:
            dst.close();src.close()
        h,counts,_=_source_read(p)
        require((h,counts)==original[n][:2])
    require(original=={n:_source_read(source/n) for n in NAMES})
    hashes={}
    for n in NAMES:
        with (tmp/n).open("rb") as f:
            hashes[n]=_hash_stream(f)
            os.fsync(f.fileno())
    receipt=dict(schema="C11_PAPER_RESTORE_ARCHIVE_V1",epoch=epoch,
                 source_inodes={n:list(original[n][2]) for n in NAMES},
                 logical_sha256={n:original[n][0] for n in NAMES},backup_sha256=hashes)
    manifest=tmp/"RECEIPT.json"
    with manifest.open("xb") as f:
        f.write(canonical(receipt));f.flush();os.fsync(f.fileno())
    archive=tmp/"backup.tar"
    with archive.open("xb") as data:
        with tarfile.open(fileobj=data,mode="w") as tar:
            for name in (*NAMES,"RECEIPT.json"):
                tar.add(tmp/name,arcname=name,recursive=False)
        data.flush();os.fsync(data.fileno())
    with archive.open("rb") as f:
        digest=_hash_stream(f)
    exported={k:receipt[k] for k in ("epoch","source_inodes","logical_sha256")}
    exported.update(archive_sha=digest,held_count=held)
    return archive,exported


def exchange_pair(archive,source,*,owner_input,owner_output,protected_volume_uuid,
                  verify_custody):
    """Frame exact bytes, then require an independently checked owner restore."""
    # No CLI output of raw bytes is enabled by this lower-level function.
    deadline=time.monotonic()+90
    readfd,writefd=owner_input.fileno(),owner_output.fileno()
    def remaining():
        secs=deadline-time.monotonic()
        require(secs>0)
        return secs
    def send(data):
        for offset in range(0,len(data),4096):
            chunk=data[offset:offset+4096]
            require(bool(select.select([], [writefd], [], remaining())[1]))
            require(os.write(writefd,chunk)==len(chunk))
    header=dict(scope="C11_PAPER_BACKUP_EXCHANGE_V1",bytes=archive.stat().st_size,
                source=source,activation_authorized=False)
    require(1<=header["bytes"]<=2**31)
    send(canonical(header)+b"\n")
    with archive.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            send(chunk)
    send(FRAME_END)
    raw=bytearray()
    while len(raw)<8192:
        require(bool(select.select([readfd], [], [], remaining())[0]))
        byte=os.read(readfd,1)
        require(len(byte)==1)
        raw.extend(byte)
        if byte==b"\n":
            break
    raw=bytes(raw)
    require(raw.endswith(b"\n"))
    response=json.loads(raw)
    require(type(response) is dict and canonical(response)+b"\n"==raw)
    # Independent existing owner authentication must consume the actual received
    # response. Its result is the root-reviewed digest, not a boolean or
    # digest supplied verbatim from the response.
    pin=verify_custody(response)
    return bind_external_restore(source,response,protected_volume_uuid=protected_volume_uuid,
                                 approved_receipt_sha=pin)
