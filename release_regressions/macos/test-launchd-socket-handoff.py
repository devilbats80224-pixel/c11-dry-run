"""Exercise macOS deferred socket publication with an isolated throwaway job."""
import errno
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import tempfile
from threading import Thread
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
    while True:
        with listener.accept()[0] as connection:
            # An early transport probe may have queued and closed on an OS that
            # published its socket eagerly. It is not a ready service request.
            if connection.recv(1) == b'?':
                try:
                    connection.sendall(b'C11_SAME_LISTENER_TWO_CLIENTS')
                except (BrokenPipeError, ConnectionResetError):
                    continue
                break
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
        peer.sendall(b'?')
        return peer.recv(256)


def require_no_service_reply(path):
    # launchd versions differ on when a pathname appears or a connect queues.
    # Test the actual application reply, not the pathname or transport readiness.
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(.3)
        try:
            peer.connect(str(path))
            peer.sendall(b'?')
            if peer.recv(256):
                raise RuntimeError('unenrolled fixture sent an application reply')
        except (TimeoutError, FileNotFoundError, ConnectionRefusedError,
                ConnectionResetError, BrokenPipeError):
            pass


def check_eager_transport_on_host(root):
    # The hosted runner created the pathname early; explicitly cover a real
    # bound socket that has no verified application reply and a false positive.
    path = root / 'eager.sock'
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        listener.listen()
        require_no_service_reply(path)
        with listener.accept()[0] as queued:
            if queued.recv(1) != b'?':
                raise RuntimeError('eager transport did not actually receive probe')

        def respond_early():
            listener.settimeout(1)
            with listener.accept()[0] as peer:
                if peer.recv(1) == b'?':
                    peer.sendall(RESPONSE)

        thread = Thread(target=respond_early)
        thread.start()
        try:
            try:
                require_no_service_reply(path)
            except RuntimeError as exc:
                if str(exc) != 'unenrolled fixture sent an application reply':
                    raise
            else:
                raise RuntimeError('early application response was incorrectly accepted')
        finally:
            thread.join(timeout=2)


def exercise(registration_only):
    domain = f'gui/{os.getuid()}'
    if launch('print', domain).returncode:
        domain = f'user/{os.getuid()}'
    with tempfile.TemporaryDirectory(prefix='c11-sock-', dir='/private/tmp') as raw:
        root = Path(raw)
        check_eager_transport_on_host(root)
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
            require_no_service_reply(endpoint)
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
