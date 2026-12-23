"""Stage one hash-bound audit archive to an independently authorized volume.

This is an owner-side receive primitive, not permission to transfer private
data, a source reader, a final OCI claim, or an installed A1 endpoint.
"""
import hashlib
import os
import re
import stat

FRAME_END=b"C11_PAPER_BACKUP_FRAME_END_V1\n"


def retain_archive(directory_fd, stream, *, mount_identity, epoch, sha256, expected_bytes):
    directory=os.fstat(directory_fd)
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=os.geteuid()
            or stat.S_IMODE(directory.st_mode)!=0o700 or type(mount_identity) is not tuple
            or len(mount_identity)!=2 or (directory.st_dev,directory.st_ino)!=mount_identity
            or type(epoch) is not str or re.fullmatch(r"[a-f0-9]{32}",epoch) is None
            or type(sha256) is not str or re.fullmatch(r"[a-f0-9]{64}",sha256) is None
            or type(expected_bytes) is not int or not 1<=expected_bytes<=2**31):
        raise PermissionError("PAPER_EXTERNAL_RECOVERY_APPROVAL_REFUSED")
    name=f"{epoch}-same-account-recovery.tar"
    partial=f".{name}.partial"
    fd=os.open(partial,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
               0o600,dir_fd=directory_fd)
    created=os.fstat(fd)
    def same_part():
        return os.path.samestat(created,os.stat(partial,dir_fd=directory_fd,follow_symlinks=False))
    linked=False
    try:
        with os.fdopen(fd,"wb") as out:
            total=0; h=hashlib.sha256()
            while total<expected_bytes:
                block=stream.read(min(1024*1024,expected_bytes-total))
                if type(block) is not bytes or not block or total+len(block)>expected_bytes:
                    raise PermissionError("PAPER_EXTERNAL_RECOVERY_ARCHIVE_SIZE_REFUSED")
                out.write(block);h.update(block);total+=len(block)
            if stream.read(len(FRAME_END))!=FRAME_END or h.hexdigest()!=sha256:
                raise PermissionError("PAPER_EXTERNAL_RECOVERY_ARCHIVE_SHA_REFUSED")
            out.flush();os.fsync(out.fileno())
        if not same_part() or not os.path.samestat(directory,os.fstat(directory_fd)):
            raise PermissionError("PAPER_EXTERNAL_RECOVERY_INODE_REFUSED")
        os.link(partial,name,src_dir_fd=directory_fd,dst_dir_fd=directory_fd,follow_symlinks=False)
        linked=True
        os.unlink(partial,dir_fd=directory_fd)
        os.fsync(directory_fd)
    finally:
        if not linked:
            try:
                if same_part():
                    os.unlink(partial,dir_fd=directory_fd)
                    os.fsync(directory_fd)
            except FileNotFoundError:
                pass
    return dict(epoch=epoch,sha256=sha256,bytes=expected_bytes,activation_authorized=False)


def _verify_external_directory(destination_fd,approved_mount,approved_uuid):
    import plistlib
    import subprocess
    from pathlib import Path
    denied="PAPER_EXTERNAL_RECOVERY_DEVICE_REFUSED"
    if (type(approved_mount) is not str or not Path(approved_mount).is_absolute()
            or type(approved_uuid) is not str or not re.fullmatch(
                r"[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}",approved_uuid)):
        raise PermissionError(denied)
    mount=Path(approved_mount)
    info=plistlib.loads(subprocess.check_output(
        ('/usr/sbin/diskutil','info','-plist',approved_mount),timeout=5))
    if (info.get("MountPoint")!=approved_mount or info.get("VolumeUUID")!=approved_uuid
            or info.get("Internal") is not False or info.get("BusProtocol")!="USB"):
        raise PermissionError(denied)
    directory=os.fstat(destination_fd)
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=os.geteuid()
            or stat.S_IMODE(directory.st_mode)!=0o700 or directory.st_dev!=mount.stat().st_dev):
        raise PermissionError(denied)
    # Only Mac can establish the external media, using its actual opened folder.
    import fcntl
    # Darwin canonical F_GETPATH, not an extension or user-selected string.
    real=Path(os.fsdecode(fcntl.fcntl(destination_fd,50,b"\0"*1024).split(b"\0",1)[0]))
    if (mount not in real.parents or real.resolve(strict=True)!=real
            or not os.path.samestat(directory,real.stat())):
        raise PermissionError(denied)
    return real,(directory.st_dev,directory.st_ino)


def retain_verified_archive(directory_fd,stream,*,approved_mount,approved_uuid,epoch,sha256,expected_bytes):
    """Authorize physical owner location before writing any byte."""
    _,identity=_verify_external_directory(directory_fd,approved_mount,approved_uuid)
    return retain_archive(directory_fd,stream,mount_identity=identity,epoch=epoch,sha256=sha256,
                          expected_bytes=expected_bytes)


def verify_external_restore(*, destination_fd, approved_mount, approved_uuid,
                            archive_name, restore_name, source_custody_receipt):
    """Mac-side proof of independently restored A1 capture, never an issuer.

    The expected mount and UUID are supplied by the protected owner config,
    not any package or stream. The receipt is read from the pinned existing
    source custody path by the calling owner controller. No source or dockerd
    access, no runtime dependency on this device.
    """
    import json
    from .a1_independent_restore_review import NAMES, _check_archive, _source_read
    denied="PAPER_EXTERNAL_RECOVERY_DEVICE_REFUSED"
    if (type(archive_name) is not str or not re.fullmatch(r"[a-f0-9]{32}-same-account-recovery\.tar",archive_name)
            or restore_name!="independent-restore"):
        raise PermissionError(denied)
    real,directory=_verify_external_directory(destination_fd,approved_mount,approved_uuid)
    r=real/restore_name
    a=real/archive_name
    if (not stat.S_ISDIR(r.lstat().st_mode) or r.stat().st_dev!=directory[0]
            or a.lstat().st_dev!=directory[0]):
        raise PermissionError(denied)
    receipt=source_custody_receipt
    if (type(receipt) is not dict or set(receipt)!={"epoch","archive_sha","source_inodes","logical_sha256","held_count"}
            or receipt["epoch"]!=archive_name[:32] or type(receipt["archive_sha"]) is not str
            or not re.fullmatch(r"[a-f0-9]{64}",receipt["archive_sha"])):
        raise PermissionError("PAPER_EXTERNAL_RECOVERY_SOURCE_REFUSED")
    archived=_check_archive(a,r,receipt["archive_sha"])
    if any(archived[k]!=receipt[k] for k in ("epoch","source_inodes","logical_sha256")):
        raise PermissionError("PAPER_EXTERNAL_RECOVERY_SOURCE_REFUSED")
    native={n:_source_read(r/n) for n in NAMES}
    if ({n:native[n][0] for n in NAMES}!=receipt["logical_sha256"] or
            not (native[NAMES[0]][1]["held"]==native[NAMES[1]][1]["active_slots"]==receipt["held_count"])):
        raise PermissionError("PAPER_EXTERNAL_RECOVERY_RESTORE_REFUSED")
    scope=dict(schema="C11_OWNER_EXTERNAL_RESTORE_PROOF_V1",epoch=receipt["epoch"],
               archive_sha=receipt["archive_sha"],volume_uuid=approved_uuid,
               source_inodes=receipt["source_inodes"],logical_sha256=receipt["logical_sha256"],
               held_count=native[NAMES[0]][1]["held"],activation_authorized=False)
    scope["external_restore_sha"]=hashlib.sha256(
        json.dumps(scope,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return scope
