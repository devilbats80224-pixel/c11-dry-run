"""Offline verification contract for a separately enrolled writer transport.

No issuer, mount reader, launcher or activation is provided here. The caller's
expected observations and public pins must come from the installed owner, not
the socket or the envelope. A verified receipt does not admit a PID-zero peer
or authorize consuming or activating a writer.
"""
import os
from pathlib import Path
import re
import stat
from threading import Lock
from hashlib import sha256

from binding import canonical, load
from standing_release_receipt import _supported_pin, _verify_signature

SCHEMA = 'C11_OPERATIONAL_WRITER_TRANSPORT_V1'
DOMAIN = b'C11/OPERATIONAL-WRITER-TRANSPORT/V1\x00'
IDS = frozenset(('control', 'socket', 'mount', 'ledger', 'writer'))
PIDS = frozenset(('listener_pid', 'listener_start_ticks', 'child_pid', 'child_start_ticks'))
HASHES = frozenset(('install_sha', 'child_cid', 'predecessor_sha', 'challenge', 'nonce'))
BINDINGS = IDS | PIDS | HASHES | {'epoch', 'child_cgroup', 'candidate_image'}
FIELDS = BINDINGS | {'schema', 'issuer', 'issued_ms', 'expires_ms'}


def _matches(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value, re.ASCII) is not None


def _inode(value):
    return (type(value) is list and len(value) == 2
            and type(value[0]) is int and 0 <= value[0] < 2**64
            and type(value[1]) is int and 0 < value[1] < 2**64)


def _scope(value):
    return (type(value) is dict and set(value) == BINDINGS
            and all(_inode(value[k]) for k in IDS)
            and len({tuple(value[k]) for k in IDS}) == len(IDS)
            and all(type(value[k]) is int and 1 < value[k] < 2**64 for k in PIDS)
            and value['listener_pid'] != value['child_pid']
            and all(_matches(r'[0-9a-f]{64}', value[k]) for k in HASHES)
            and _matches(r'[0-9a-f]{32}', value['epoch'])
            and value['challenge'] != value['nonce']
            and _matches(r'sha256:[0-9a-f]{64}', value['candidate_image'])
            and _matches(r'/[a-zA-Z0-9_./:-]{1,511}', value['child_cgroup'])
            and all(p not in ('', '.', '..') for p in value['child_cgroup'].split('/')[1:])
            and value['child_cgroup'].split('/')[-1] in
                (value['child_cid'], 'docker-'+value['child_cid']+'.scope'))


def verify_writer_transport(data, signature, *, expected, transport_key,
                            expected_transport_key_sha, release_key, policy_key, now_ms):
    """Return a boolean only; enrollment and irreversible claim stay external."""
    if (not _scope(expected) or type(data) is not bytes or not 0 < len(data) <= 8192
            or type(now_ms) is not int or not 0 < now_ms < 2**64
            or not all(_supported_pin(k) for k in (transport_key, release_key, policy_key))
            or len({transport_key, release_key, policy_key}) != 3
            or not _matches(r'[0-9a-f]{64}', expected_transport_key_sha)
            or sha256(transport_key).hexdigest() != expected_transport_key_sha):
        return False
    try:
        row = load(data, 8192)
        if (type(row) is not dict or set(row) != FIELDS or canonical(row) != data
                or row['schema'] != SCHEMA or row['issuer'] != expected_transport_key_sha):
            return False
        scope = {key: row[key] for key in BINDINGS}
        if not _scope(scope) or scope != expected:
            return False
        issued, expires = row['issued_ms'], row['expires_ms']
        if (type(issued) is not int or type(expires) is not int
                or not 0 < issued <= now_ms < expires <= issued + 30_000):
            return False
        return _verify_signature(transport_key, signature, DOMAIN + data) is True
    except (ValueError, TypeError, KeyError, UnicodeError, OSError, ImportError):
        return False

CONTROL_MOUNT = '/run/c11-paper-supervisor'
RECEIPT_FILE = 'operational-transport.json'
SOCKET_FILE = 'operational-writer.sock'


def _same_identity(info, expected):
    return (info.st_dev, info.st_ino) == tuple(expected)


def _check_control(directory_fd, expected, mountinfo):
    """Pin native mount topology and root custody, without interpreting any grant."""
    root = os.fstat(directory_fd)
    rows = [row.split(' - ', 1)[0].split() for row in mountinfo.splitlines()]
    selected = [r for r in rows if len(r) > 5 and r[4] == CONTROL_MOUNT]
    if (len(selected) != 1
            or not {'ro', 'nosuid', 'nodev', 'noexec'} <= set(selected[0][5].split(','))
            or any(len(r) > 5 and r[4].startswith(CONTROL_MOUNT + '/') for r in rows)
            or not os.fstatvfs(directory_fd).f_flag & os.ST_RDONLY
            or not stat.S_ISDIR(root.st_mode) or (root.st_uid, root.st_gid) != (0, 2000)
            or stat.S_IMODE(root.st_mode) != 0o750
            or not _same_identity(root, expected['control'])):
        raise PermissionError('C11_OPERATIONAL_TRANSPORT_CONTROL_REFUSED')
    socket = os.stat(SOCKET_FILE, dir_fd=directory_fd, follow_symlinks=False)
    if (not stat.S_ISSOCK(socket.st_mode) or (socket.st_uid, socket.st_gid) != (0, 2000)
            or stat.S_IMODE(socket.st_mode) != 0o660
            or not _same_identity(socket, expected['socket'])):
        raise PermissionError('C11_OPERATIONAL_TRANSPORT_SOCKET_REFUSED')


def read_writer_transport(*, expected, transport_key, expected_transport_key_sha,
                          release_key, policy_key, now_ms):
    """Read only existing sealed root custody; never consume a claim or connect."""
    if not _scope(expected):
        return False
    try:
        directory_fd = os.open(CONTROL_MOUNT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                               | os.O_CLOEXEC)
        try:
            def check():
                _check_control(directory_fd, expected, Path('/proc/self/mountinfo').read_text())
                root = os.stat(CONTROL_MOUNT, follow_symlinks=False)
                if not _same_identity(root, expected['control']):
                    raise PermissionError('C11_OPERATIONAL_TRANSPORT_CONTROL_REFUSED')
            check()
            fd = os.open(RECEIPT_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                         | os.O_CLOEXEC, dir_fd=directory_fd)
            with os.fdopen(fd, 'rb') as stream:
                def file_identity():
                    item = os.fstat(fd)
                    named = os.stat(RECEIPT_FILE, dir_fd=directory_fd, follow_symlinks=False)
                    if (not stat.S_ISREG(item.st_mode) or (item.st_uid, item.st_gid) != (0, 2000)
                            or stat.S_IMODE(item.st_mode) != 0o440 or item.st_nlink != 1
                            or not 1 <= item.st_size <= 17000
                            or not os.path.samestat(item, named)):
                        raise PermissionError('C11_OPERATIONAL_TRANSPORT_RECEIPT_REFUSED')
                    return item.st_size, item.st_dev, item.st_ino, item.st_mtime_ns, item.st_ctime_ns
                first = file_identity()
                raw = stream.read(17001)
                if len(raw) != first[0] or file_identity() != first:
                    return False
            check()
            envelope = load(raw, 17000)
            if (set(envelope) != {'receipt', 'signature'} or canonical(envelope) != raw
                    or not _matches(r'(?:[0-9a-f]{2}){1,8192}', envelope['receipt'])
                    or not _matches(r'(?:[0-9a-f]{2}){1,72}', envelope['signature'])):
                return False
            return verify_writer_transport(
                bytes.fromhex(envelope['receipt']), bytes.fromhex(envelope['signature']),
                expected=expected, transport_key=transport_key,
                expected_transport_key_sha=expected_transport_key_sha,
                release_key=release_key, policy_key=policy_key, now_ms=now_ms)
        finally:
            os.close(directory_fd)
    except (ValueError, TypeError, KeyError, UnicodeError, OSError):
        return False


class ReceiverTransportAttempt:
    """One in-process attempt; root must reserve this nonce durably before send.

    Neither construction nor a successful read grants dispatch. In particular
    this state does not replace the sender's irreversible native receipt claim
    or either side's live peer checks. A new process needs a fresh challenge.
    """
    def __init__(self, *, expected, transport_key, expected_transport_key_sha, release_key, policy_key):
        if not _scope(expected):
            raise ValueError('C11_OPERATIONAL_TRANSPORT_SCOPE_REFUSED')
        self._expected = canonical(expected)
        self._transport_key = transport_key
        self._expected_transport_key_sha = expected_transport_key_sha
        self._release_key = release_key
        self._policy_key = policy_key
        self._mutex = Lock()
        self._attempted = False

    def verify_once(self, *, now_ms):
        with self._mutex:
            if self._attempted:
                return False
            self._attempted = True
        return read_writer_transport(
            expected=load(self._expected,8192),transport_key=self._transport_key,
            expected_transport_key_sha=self._expected_transport_key_sha,
            release_key=self._release_key,policy_key=self._policy_key,now_ms=now_ms)
