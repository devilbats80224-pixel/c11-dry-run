"""Pure-paper runtime handoff; import from the already approved supervisor.

There is no public CLI and importing this module cannot enroll, talk to
Docker, connect to a venue, or authorize a runtime. The supervisor owns the
one-time installed profile and passes only already-verified resources.
"""
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import subprocess

from .paper_epoch_admission import Binding, DIGEST, allocate_new

PREFIX = "/proc/self/fd"
RESOURCE_MAX = 32 * 1024 * 1024


def _read_regular_read_only(fd, *, expected_owner=None, limit=RESOURCE_MAX):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit
            or fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY
            or stat.S_IMODE(info.st_mode) & 0o222
            or (info.st_uid,info.st_gid) != (expected_owner or (os.geteuid(),os.getegid()))):
        raise ValueError("PAPER_HANDOFF_RESOURCE_NOT_READONLY")
    data = os.pread(fd, limit+1, 0)
    after = os.fstat(fd)
    if len(data)!=info.st_size or (info.st_ctime_ns,info.st_mtime_ns)!=(
            after.st_ctime_ns,after.st_mtime_ns):
        raise ValueError("PAPER_HANDOFF_RESOURCE_CHANGED")
    return data


@dataclass(frozen=True)
class ApprovedRuntime:
    """Pinned at install; never construct from a per-account request body."""
    root: Path
    image: str
    runner_sha256: str

    def __post_init__(self):
        if not self.root.is_absolute() or not self.image.startswith("sha256:") or not (
                DIGEST.fullmatch(self.image[7:]) and DIGEST.fullmatch(self.runner_sha256)):
            raise ValueError("PAPER_HANDOFF_BAD_INSTALLATION")


def start_owned_epoch(installation, identifier, *, runner_fd, public_snapshot_fd,
                      observed_image, approved_public_sha256, approved_public_check,
                      publisher_owner=None):
    """Run pinned one-time child executable while holding an exclusive epoch.

    The installed runner, not this library, is responsible for mounting
    directory_fd into a private native namespace and receiving future
    public-read relay frames. This handoff binds the initial observation
    snapshot; it does not grant exchange capability or attest the transport.
    IDs allocated before a child failure stay reserved; their files remain recoverable.
    """
    if type(installation) is not ApprovedRuntime or observed_image != installation.image:
        raise ValueError("PAPER_HANDOFF_IMAGE_MISMATCH")
    if (type(approved_public_sha256) is not str
            or not DIGEST.fullmatch(approved_public_sha256)
            or hashlib.sha256(_read_regular_read_only(public_snapshot_fd,
                        expected_owner=publisher_owner,limit=128*1024)).hexdigest() != approved_public_sha256):
        raise ValueError("PAPER_HANDOFF_PUBLIC_SNAPSHOT_MISMATCH")
    if hashlib.sha256(_read_regular_read_only(runner_fd)).hexdigest() != installation.runner_sha256:
        raise ValueError("PAPER_HANDOFF_RUNNER_MISMATCH")
    if not stat.S_IMODE(os.fstat(runner_fd).st_mode) & 0o100:
        raise ValueError("PAPER_HANDOFF_RUNNER_NOT_EXECUTABLE")
    if not os.path.exists(PREFIX):
        raise OSError("PAPER_HANDOFF_REQUIRES_LINUX")
    def verify_current_snapshot():
        raw = _read_regular_read_only(public_snapshot_fd, expected_owner=publisher_owner,limit=128*1024)
        if hashlib.sha256(raw).hexdigest()!=approved_public_sha256:
            raise ValueError("PAPER_HANDOFF_PUBLIC_SNAPSHOT_MISMATCH")
        generation=approved_public_check(raw)
        if type(generation) is not int or generation<=0:
            raise ValueError("PAPER_HANDOFF_PUBLIC_GENERATION")
        return generation
    verify_current_snapshot()
    pinned = Binding(installation.image[7:], approved_public_sha256)
    with allocate_new(installation.root, identifier, installed=pinned, observed=pinned) as epoch:
        generation = verify_current_snapshot()
        command = [f"{PREFIX}/{runner_fd}", "paper-fresh-v1", epoch.identifier,
                   installation.image, "1000", str(epoch.directory_fd), str(epoch.writer_fd),
                   str(public_snapshot_fd), approved_public_sha256,str(generation)]
        result = subprocess.run(command, pass_fds=(runner_fd,epoch.directory_fd,epoch.writer_fd,
                                                   public_snapshot_fd),
                                env={"PATH":"/usr/bin:/bin","LANG":"C"},
                                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,check=False)
        if result.returncode:
            raise RuntimeError(f"PAPER_HANDOFF_RUNNER_EXIT_{result.returncode}")
