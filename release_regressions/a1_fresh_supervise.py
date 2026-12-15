"""Bounded host-only supervisor; no Docker access or runtime/ledger mutations."""
import argparse
from hashlib import sha256
import os
import re
import subprocess
import sys

from a1_fresh_boot import ProtectedEvidence

_DENIED = 'C11_A1_FRESH_SUPERVISOR_REFUSED'


def supervise(*, directory_fd, signing_fd, request_fd, reply_fd, diagnostic_fd, _owner=0):
    """Admit already-attached resources; only the host child inherits them."""
    e = ProtectedEvidence(directory_fd, _owner)
    manifest = e.record('supervisor')
    required = {'schema', 'operation', 'launcher_sha256'}
    if (set(manifest) != required or manifest['schema'] != 'C11_A1_FRESH_SUPERVISOR_V1'
            or manifest['operation'] != 'paper_only_fresh_epoch'
            or type(manifest['launcher_sha256']) is not str
            or not re.fullmatch('[0-9a-f]{64}', manifest['launcher_sha256'])):
        raise PermissionError(_DENIED)
    fd = e._open('a1-fresh-boot.pyz')
    try:
        with os.fdopen(os.dup(fd), 'rb') as stream:
            contents = stream.read(1_048_577)
        if len(contents) > 1_048_576 or sha256(contents).hexdigest() != manifest['launcher_sha256']:
            raise PermissionError(_DENIED)
        # Keep the identical opened inode through exec; no shell, search path,
        # path-selected worker or independently-privileged installer.
        resources = (directory_fd, signing_fd, request_fd, reply_fd, diagnostic_fd)
        opt = ('directory', 'signing', 'request', 'reply', 'diagnostic')
        cmd = [sys.executable, '-I', f'/proc/self/fd/{fd}']
        for name, handle in zip(opt, resources, strict=True):
            cmd.extend((f'--{name}-fd', str(handle)))
        result = subprocess.run(cmd, pass_fds=(*resources, fd), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=50, check=False)
        if (result.returncode or result.stdout != b'NATIVE_RUN_ENTERED\n'
                or result.stderr):
            raise PermissionError(_DENIED)
        return 'NATIVE_RUN_ENTERED'
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser()
    for name in ('directory-fd', 'signing-fd', 'request-fd', 'reply-fd', 'diagnostic-fd'):
        parser.add_argument('--'+name, required=True, type=int)
    try:
        print(supervise(**vars(parser.parse_args())))
    except Exception:
        print(_DENIED, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
