"""Account allocation edge for an already-authorized paper-only supervisor.

Import-only; this neither authorizes a host nor launches a strategy or an
exchange transport. The supervisor owns the private root, the verified runtime
and market-source bindings, and must keep the lease through the native lifecycle.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import re
import stat

EPOCH = re.compile(r"[a-z0-9][a-z0-9-]{0,62}", re.ASCII)
DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
WALLET_USDT = 1000


@dataclass(frozen=True)
class Binding:
    runtime_sha256: str
    public_observation_sha256: str

    def __post_init__(self):
        for value in (self.runtime_sha256, self.public_observation_sha256):
            if type(value) is not str or not DIGEST.fullmatch(value):
                raise ValueError("PAPER_EPOCH_INVALID_BINDING")


@dataclass(frozen=True)
class Epoch:
    identifier: str
    directory: Path
    ledger: Path
    wallet_usdt: int
    binding: Binding
    directory_fd: int
    writer_fd: int


def _private_directory(fd):
    info = os.fstat(fd)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise PermissionError("PAPER_EPOCH_ROOT_NOT_PRIVATE")


@contextmanager
def allocate_new(root, identifier, *, installed, observed):
    """Allocate once, hold the lease while running, never resume/reuse a name.

    Both bindings must be supplied by the trusted caller from independently
    observed installed runtime/public data descriptors, not by an end user.
    Existing paths, including failed/abandoned epochs, are never touched.
    """
    if type(identifier) is not str or not EPOCH.fullmatch(identifier):
        raise ValueError("PAPER_EPOCH_INVALID_IDENTIFIER")
    if type(installed) is not Binding or type(observed) is not Binding or observed != installed:
        raise ValueError("PAPER_EPOCH_BINDING_MISMATCH")
    root = Path(root)
    if not root.is_absolute():
        raise ValueError("PAPER_EPOCH_ROOT_NOT_ABSOLUTE")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    root_fd = os.open(root, flags)
    try:
        _private_directory(root_fd)
        os.mkdir(identifier, mode=0o700, dir_fd=root_fd)
        epoch_fd = os.open(identifier, flags, dir_fd=root_fd)
        try:
            _private_directory(epoch_fd)
            lock = os.open("writer.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
                           | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=epoch_fd)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                # Leave the native ledger absent so its own exact migrations
                # initialize it. Never copy a prior database, even if empty.
                os.fsync(epoch_fd)
                os.fsync(root_fd)
                directory = root / identifier
                yield Epoch(identifier, directory, directory / "trades.paper.sqlite",
                            WALLET_USDT, installed, epoch_fd, lock)
            finally:
                os.close(lock)
        finally:
            os.close(epoch_fd)
    finally:
        os.close(root_fd)
