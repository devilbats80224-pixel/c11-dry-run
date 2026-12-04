"""Exercise macOS deferred socket publication with an isolated throwaway job."""
import errno
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import tempfile
import time

LAUNCH = '/bin/launchctl'
RESPONSE = b'C11_SAME_LISTENER_TWO_CLIENTS'
ACCEPTOR = r"""
import ctypes
from pathlib import Path
import socket
import sys
if not Path(sys.argv[1]).is_file():
    raise SystemExit(2)  # the service refuses before requesting its launchd socket
api = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
pointer = ctypes.POINTER(ctypes.c_int)()
count = ctypes.c_size_t()
if api.launch_activate_socket(b'PaperPolicy', ctypes.byref(pointer), ctypes.byref(count)) or count.value != 1:
    raise SystemExit(2)
with socket.socket(fileno=pointer[0]) as listener:
    listener.settimeout(6)
    with listener.accept()[0] as connection:
        connection.sendall(b'C11_SAME_LISTENER_TWO_CLIENTS')
"""


def launch(*args):
    return subprocess.run((LAUNCH, *args), capture_output=True, text=True, check=False, timeout=10)


def checked(case, *args):
    result = launch(*args)
    if result.returncode:
        raise RuntimeError(f'{case}: launchctl exit {result.returncode}: {result.stderr.strip()}')
    return result.stdout


def read_response(path, *, seconds=17):
    deadline = time.monotonic() + seconds  # launchd may throttle a second spawn to ten seconds
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(6)
        while True:
            try:
                peer.connect(str(path))
                break
            except OSError as exc:
                if exc.errno not in (errno.ENOENT, errno.ECONNREFUSED) or time.monotonic() >= deadline:
                    raise
                time.sleep(.05)
        return peer.recv(256)


def exercise(registration_only):
    domain = f'gui/{os.getuid()}'
    if launch('print', domain).returncode:
        domain = f'user/{os.getuid()}'
    with tempfile.TemporaryDirectory(prefix='c11-sock-', dir='/private/tmp') as raw:
        root = Path(raw)
        label = f'org.pokadot.c11.sandbox.{root.name.rsplit("-", 1)[1]}'
        target = f'{domain}/{label}'
        installer = root / 'fixture.plist'
        endpoint = root / 'in.sock'
        fixture = root / 'fixture.py'
        ready = root / 'fixture-readiness'
        fixture.write_text(ACCEPTOR)
        spec = dict(Label=label, Program='/usr/bin/python3',
                    ProgramArguments=['/usr/bin/python3', '-I', '-S', '-B', str(fixture), str(ready)],
                    RunAtLoad=False, ThrottleInterval=1,
                    Sockets={'PaperPolicy':{'SockType':'stream','SockPathMode':0o600,
                                            'SockPathName':str(endpoint)}})
        installer.write_bytes(plistlib.dumps(spec))
        checked('fixture registration', 'bootstrap', domain, str(installer))
        try:
            proof = checked('fixture readback', 'print', target)
            if f'path = {endpoint}' not in proof:
                raise RuntimeError('registered listing has the wrong socket')
            checked('fixture initial invocation without readiness', 'kickstart', target)
            deadline = time.monotonic() + 5
            while True:
                status = checked('fixture refusal readback', 'print', target)
                if 'last exit code = 2' in status:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError('idle fixture did not refuse prior to requesting the socket')
                time.sleep(.05)
            if endpoint.is_socket():
                raise RuntimeError('socket was exposed while fixture readiness was absent')
            if not registration_only:
                ready.touch(exist_ok=False)
                # On modern launchd the path may not be published until first activation.
                # Never call this for the real service before protected enrollment.
                checked('isolated initial activation', 'kickstart', target)
            for client in (1, 2):
                try:
                    response = read_response(endpoint, seconds=1 if registration_only else 17)
                except OSError as exc:
                    raise RuntimeError(f'client {client}: socket unavailable; errno={exc.errno}') from None
                if response != RESPONSE:
                    raise RuntimeError(f'client {client}: expected exact fixture response; received {len(response)} bytes')
            if not endpoint.is_socket():
                raise RuntimeError('listener path vanished after both clients')
            print('C11_MAC_DETACHED_SOCKET_PUBLISHED_TWO_CLIENTS')
        finally:
            checked('isolated cleanup', 'bootout', target)


if __name__ == '__main__':
    if sys.platform != 'darwin' or os.getuid() == 0:
        raise SystemExit('macOS regular-user session required')
    try:
        exercise(sys.argv[1:] == ['--registration-only'])
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as err:
        raise SystemExit(str(err)) from None
