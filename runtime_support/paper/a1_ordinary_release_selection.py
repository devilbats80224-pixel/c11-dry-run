"""Guarded owner-side ordinary release selection; never start any container."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat

INSTALL = Path("/etc/c11-paper-supervisor")
LOCK = "ordinary-release-owner.lock"
PROFILE = "installed.json"
DENIED = "PAPER_ORDINARY_RELEASE_SELECTION_REFUSED"
HX = re.compile(r"[0-9a-f]{64}", re.ASCII)
PROFILE_FIELDS = {"schema", "installation_id", "manifest", "catalog", "public_mount", "paper_only"}
INSTALLED_FIELDS = {"worker_image", "environment_sha256", "public_network", "profile", "profile_sha256",
                    "publisher_image", "publisher_volume", "publisher_relative_path"}


def canonical(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def require(ok):
    if not ok:
        raise PermissionError(DENIED)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def is_hex(value):
    return type(value) is str and HX.fullmatch(value) is not None


def profile_transition(old, candidate):
    """Validate a manifest-only owner upgrade (or its exact reverse)."""
    require(type(old) is bytes and type(candidate) is bytes)
    a, b = (json.loads(raw) for raw in (old, candidate))
    for raw, row in ((old, a), (candidate, b)):
        require(type(row) is dict and set(row) == INSTALLED_FIELDS and canonical(row) == raw)
        p = row["profile"]
        require(type(p) is dict and set(p) == PROFILE_FIELDS and p["schema"] == "C11_SUPERVISOR_INSTALL_V1"
                and p["paper_only"] is True and all(is_hex(p[k]) for k in ("installation_id", "manifest", "catalog"))
                and type(p["public_mount"]) is list and len(p["public_mount"]) == 4
                and all(type(v) is int and 0 < v < 2**64 for v in p["public_mount"])
                and digest(canonical(p)) == row["profile_sha256"]
                and type(row["worker_image"]) is str and row["worker_image"].startswith("sha256:")
                and is_hex(row["worker_image"][7:]))
    require({k for k in a if a[k] != b[k]} == {"worker_image", "profile", "profile_sha256"}
            and {k for k in a["profile"] if a["profile"][k] != b["profile"][k]} == {"manifest"})
    return a, b


def _same(a, b):
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_gid, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _read(root, name, mode=0o444):
    fd = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
    try:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) == (0, 0, mode)
                and 0 < st.st_size <= 16384)
        data = os.pread(fd, 16385, 0)
        require(len(data) == st.st_size and _identity(st) == _identity(os.fstat(fd)) ==
                _identity(os.stat(name, dir_fd=root, follow_symlinks=False)))
        return data, _identity(st)
    finally:
        os.close(fd)


@contextmanager
def release_serialization():
    """A preinstalled, shared fail-closed guard; never bootstrap it on demand."""
    require(os.geteuid() == 0)
    root = os.open(INSTALL, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    lock = None
    try:
        r = os.fstat(root)
        require((r.st_uid, r.st_gid, stat.S_IMODE(r.st_mode)) == (0, 0, 0o700))
        lock = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=root)
        st = os.fstat(lock)
        require(stat.S_ISREG(st.st_mode) and (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode), st.st_nlink, st.st_size)
                == (0, 0, 0o400, 1, 0))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def check():
            require(_same(r, INSTALL.lstat()) and _identity(st) ==
                    _identity(os.stat(LOCK, dir_fd=root, follow_symlinks=False)) == _identity(os.fstat(lock)))

        check()
        yield root, check
        check()
    finally:
        if lock is not None:
            os.close(lock)
        os.close(root)


def _write_new(root, name, payload):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o400, dir_fd=root)
    with os.fdopen(fd, "wb") as fs:
        fs.write(payload)
        fs.flush()
        os.fchmod(fs.fileno(), 0o444)
        os.fsync(fs.fileno())


def commit_verified_profile(root, check, *, old, expected_identity, candidate, final_owner_verification):
    """CAS only inside the existing owner lease and an actual suspended-workflow proof.

    The required last verifier must recheck the elected launch-entry custody,
    physical writer fence, exact image, quiescent archive and eligible-container
    census from protected actual sources; this primitive establishes none itself.
    """
    profile_transition(old, candidate)
    check()
    require(_read(root, PROFILE) == (old, expected_identity))
    checkpoint = "installed.before." + digest(old) + ".json"
    try:
        _write_new(root, checkpoint, old)
    except FileExistsError:
        require(_read(root, checkpoint)[0] == old)
    os.fsync(root)
    temp = ".ordinary-profile-" + secrets.token_hex(16)
    _write_new(root, temp, candidate)
    try:
        require(final_owner_verification() is None)
        check()
        require(_read(root, PROFILE) == (old, expected_identity) and _read(root, temp)[0] == candidate)
        os.replace(temp, PROFILE, src_dir_fd=root, dst_dir_fd=root)
        os.fsync(root)
        check()
        require(_read(root, PROFILE)[0] == candidate)
    finally:
        try:
            os.unlink(temp, dir_fd=root)
        except FileNotFoundError:
            pass
    return digest(candidate)


def guarded_entry(operation, argv):
    """The packaged installed owner launchers share the same exact lock."""
    import sys
    try:
        from .a1_ordinary_owner_install import instance_record, require_no_legacy_launch_entry
        with release_serialization() as (root, recheck):
            recheck()
            instance_record(root)
            require_no_legacy_launch_entry()
            status = operation(argv)
            recheck()
            return status
    except (OSError, ValueError, TypeError, RuntimeError):
        print(DENIED, file=sys.stderr)
        return 2
