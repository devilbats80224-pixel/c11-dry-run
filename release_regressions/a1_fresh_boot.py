"""Inherited protected Linux capability entrypoint; never starts/stops containers."""
import argparse
import fcntl
import json
import os
import socket
import sqlite3
import stat
import sys
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fresh_epoch_receipt import inspect_signed_fresh_ticket
from fresh_policy_boot import serve_a1_guarded_fresh_attach

_DENIED = 'C11_A1_FRESH_DESCRIPTOR_REFUSED'
_LIMIT = 256 * 1024


class ProtectedEvidence:
    def __init__(self, directory_fd, owner=0):
        self.fd, self.owner = directory_fd, owner
        d = os.fstat(directory_fd)
        if not stat.S_ISDIR(d.st_mode) or d.st_uid != owner or d.st_mode & 0o077:
            raise PermissionError(_DENIED)

    def _open(self, name, registry=False):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        try:
            st = os.fstat(fd)
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != self.owner or st.st_nlink != 1 or
                    st.st_mode & (0o077 if registry else 0o277)):
                raise PermissionError(_DENIED)
            return fd
        except BaseException:
            os.close(fd)
            raise

    def raw(self, name):
        with os.fdopen(self._open(name), 'rb') as file:
            body = file.read(_LIMIT + 1)
        if not body or len(body) > _LIMIT:
            raise PermissionError(_DENIED)
        return body

    def record(self, name):
        def unique(items):
            result = dict(items)
            if len(result) != len(items):
                raise PermissionError(_DENIED)
            return result
        body = json.loads(self.raw(name + '.json'), object_pairs_hook=unique)
        if type(body) is not dict:
            raise PermissionError(_DENIED)
        return body

    def registry(self):
        # The directory itself is pinned by fd and inaccessible to other users;
        # sqlite needs writable siblings for journal/locking. Never creates DB.
        os.close(self._open('fresh-registry.sqlite', registry=True))
        return sqlite3.connect(
            f'file:/proc/self/fd/{self.fd}/fresh-registry.sqlite?mode=rw',
            uri=True, isolation_level=None, timeout=2)


def sign_on_capability(sock, body, public):
    if len(body) > _LIMIT or sock.family != socket.AF_UNIX or sock.type != socket.SOCK_SEQPACKET:
        raise PermissionError(_DENIED)
    sock.sendall(body)
    signed = sock.recv(65)
    if len(signed) != 64:
        raise PermissionError(_DENIED)
    Ed25519PublicKey.from_public_bytes(public).verify(signed, body)
    return signed


def run(*, directory_fd, signing_fd, request_fd, reply_fd, diagnostic_fd, _owner=0,
        _clock=lambda: time.time_ns() // 1_000_000):
    evidence = ProtectedEvidence(directory_fd, _owner)
    fds = (directory_fd, signing_fd, request_fd, reply_fd, diagnostic_fd)
    if len(set(fds)) != len(fds) or min(fds) < 3:
        raise PermissionError(_DENIED)
    pipe_ids = set()
    # The supervisor reads requests and diagnostics, and writes replies.
    # Different descriptor integers can still refer to the same Linux FIFO.
    for fd, mode in zip(fds[2:], (os.O_RDONLY, os.O_WRONLY, os.O_RDONLY), strict=True):
        info = os.fstat(fd)
        identity = (info.st_dev, info.st_ino)
        if (not stat.S_ISFIFO(info.st_mode) or identity in pipe_ids or
                (fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE) != mode):
            raise PermissionError(_DENIED)
        pipe_ids.add(identity)
    with socket.socket(fileno=os.dup(signing_fd)) as signer:
        if signer.family != socket.AF_UNIX or signer.type != socket.SOCK_SEQPACKET:
            raise PermissionError(_DENIED)
        signer.settimeout(2)
        # A connected descriptor is issued upstream; there is no path lookup,
        # bind/connect, or way for a worker request to select the signer.
        signer.getpeername()
        return serve_a1_guarded_fresh_attach(
            review=evidence.record('review'), scope=evidence.record('scope'),
            staged_attach=evidence.record('staged-attach'), receipt=evidence.raw('release-receipt'),
            signature=evidence.raw('release-signature'),
            read_operator_review=lambda: evidence.record('operator-review'),
            read_final_oci=lambda: evidence.record('oci-proof'),
            read_account_proof=lambda: evidence.record('account-proof'),
            read_enrolled_roles=lambda: evidence.record('roles'),
            read_installed_registration=lambda: evidence.record('registration'),
            read_artifact_hashes=lambda: evidence.record('artifacts'),
            read_policy=lambda: evidence.record('policy'), read_attach=lambda: evidence.record('actual-attach'),
            request_fd=request_fd, reply_fd=reply_fd, diagnostic_fd=diagnostic_fd,
            native_verify=lambda data, sig, key, exact, now:
                inspect_signed_fresh_ticket(data, sig, key, exact, now) is not None,
            native_policy_sign=lambda body, key: sign_on_capability(signer, body, key),
            open_registry=evidence.registry, clock_ms=_clock)


def main():
    parser = argparse.ArgumentParser()
    for name in ('directory-fd', 'signing-fd', 'request-fd', 'reply-fd', 'diagnostic-fd'):
        parser.add_argument('--' + name, required=True, type=int)
    try:
        print(run(**vars(parser.parse_args())))
    except Exception:
        print(_DENIED, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
