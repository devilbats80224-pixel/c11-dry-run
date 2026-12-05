"""Narrow no-overwrite enrollment deposit primitives; no CLI and no consent source."""
from dataclasses import dataclass
import fcntl
import os
import secrets
import stat


@dataclass(frozen=True)
class FixedDirectories:
    state: int
    binaries: int
    uid: int

    def validate(self):
        for fd in (self.state,self.binaries):
            s=os.fstat(fd)
            if (not stat.S_ISDIR(s.st_mode) or s.st_uid!=self.uid
                    or s.st_mode & 0o022):
                raise PermissionError('C11_ENROLLMENT_DIRECTORY_UNTRUSTED')


def deposit_reviewed_bytes(dirs, operations):
    """Called only after the separate verified owner approval and scope recheck.

    Every final name is exclusive. A stopped transaction never exposes the
    enrollment marker early; interrupted unmarked deposits require review.
    """
    dirs.validate()
    modes={'verify-pinned-signature':0o555,'standing.json':0o444,'enrollment.json':0o444}
    order=tuple(modes)
    if tuple(x[0] for x in operations) not in (order,order[1:]):
        raise PermissionError('C11_ENROLLMENT_FINAL_MARKER_NOT_LAST')
    targets=[]
    for name,body,mode in operations:
        if mode!=modes[name] or type(body) is not bytes or not 0<len(body)<=4*1024*1024:
            raise PermissionError('C11_ENROLLMENT_OBJECT_INVALID')
        targets.append((dirs.binaries if name==order[0] else dirs.state,name,body,mode))
    # flock on the already open directory leaves no extra protected files.
    fcntl.flock(dirs.state,fcntl.LOCK_EX)
    temporary=[]
    installed=[]
    try:
        dirs.validate()
        for fd,name,_,_ in targets:
            try:
                os.stat(name,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise FileExistsError(name)
        for fd,name,body,mode in targets:
            temp='.enrollment-'+secrets.token_hex(12)
            fp=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=fd)
            temporary.append((fd,temp,name))
            with os.fdopen(fp,'wb') as stream:
                stream.write(body)
                stream.flush()
                os.fchmod(stream.fileno(),mode)
                os.fsync(stream.fileno())
        for fd,temp,name in temporary:
            os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
            installed.append((fd,name))
            os.fsync(fd)
    except Exception:
        for fd,name in reversed(installed):
            os.unlink(name,dir_fd=fd)
        raise
    finally:
        for fd,temp,_ in temporary:
            os.unlink(temp,dir_fd=fd)
        fcntl.flock(dirs.state,fcntl.LOCK_UN)
    return True
