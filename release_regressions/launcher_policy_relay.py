"""Forward a policy request from a pinned Docker attach session to a trusted provider.

No key handling, enrollment, or Docker control. The caller owns container
identity and must supply the already-enrolled provider with its own deadline.
"""
import json
import os
import re
import select
import time

_HASH = re.compile(r'[a-f0-9]{64}')
_FIELDS = {'schema', 'challenge', 'receipt_sha256'}
_MAC_SOCKET_NAME = 'PaperPolicy'
_MAC_SOCKET_PATH = '/var/run/org.pokadot.paper-release.sock'


def expected_mac_policy_service_spec():
    return {
        'Label': 'org.pokadot.paper-release',
        'BundleProgram': 'Contents/MacOS/paper-release-policy',
        'RunAtLoad': False,
        'Sockets': {_MAC_SOCKET_NAME: {
            'SockType': 'stream', 'SockPathName': _MAC_SOCKET_PATH,
            # The filesystem is not the authorization layer. Check the kernel peer UID.
            'SockPathMode': 0o666,
        }},
    }



def frame(doc):
    return json.dumps(doc, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n'


def relay_policy_exchange(request_fd, reply_fd, provider, *, timeout_s=2, allow_clean_eof=False):
    return _relay_exchange(request_fd,reply_fd,provider,timeout_s=timeout_s,
                           allow_clean_eof=allow_clean_eof,fresh=False)


def relay_fresh_policy_exchange(request_fd,reply_fd,broker,*,timeout_s=2,allow_clean_eof=False):
    """Only trusted staging for a pinned fresh launch may select this relay."""
    return _relay_exchange(request_fd,reply_fd,broker,timeout_s=timeout_s,
                           allow_clean_eof=allow_clean_eof,fresh=True)


def _relay_exchange(request_fd,reply_fd,provider,*,timeout_s,allow_clean_eof,fresh):
    if request_fd == reply_fd or not 0 < timeout_s <= 5:
        raise ValueError('C11_HOST_POLICY_RELAY_INVALID_ARGUMENT')
    deadline = time.monotonic() + timeout_s
    request = bytearray()
    limit=512 if fresh else 256
    while len(request) < limit:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([request_fd], [], [], left)[0]:
            raise TimeoutError('C11_HOST_POLICY_RELAY_PROBE_TIMEOUT')
        packet = os.read(request_fd, limit - len(request))
        if not packet:
            if not request and allow_clean_eof:
                return False
            raise ValueError('C11_HOST_POLICY_RELAY_PROBE_EOF')
        request.extend(packet)
        if b'\n' in packet:
            break
    if not request.endswith(b'\n') or request.count(b'\n') != 1:
        raise ValueError('C11_HOST_POLICY_RELAY_PROBE_FRAME')
    try:
        doc = json.loads(request)
        consumes=fresh and type(doc) is dict and doc.get('schema')=='C11_FRESH_POLICY_CONSUME_V1'
        fields=_FIELDS|{'owner_nonce','volume_identity','scope_digest'} if consumes else _FIELDS
        schema='C11_FRESH_POLICY_CONSUME_V1' if consumes else 'C11_POLICY_PROBE_V1'
        if (type(doc) is not dict or set(doc)!=fields or frame(doc)!=request
                or doc['schema']!=schema or not all(type(doc[k]) is str and _HASH.fullmatch(doc[k])
                                                    for k in fields-{'schema'})):
            raise ValueError
    except (UnicodeError, ValueError) as exc:
        raise ValueError('C11_HOST_POLICY_RELAY_PROBE_FORMAT') from exc
    if consumes:
        status,signature=provider.consume_signed(doc['challenge'],doc['receipt_sha256'],doc['owner_nonce'],
                                                doc['volume_identity'],doc['scope_digest'])
    else:
        status,signature=provider(doc['challenge'],doc['receipt_sha256'])
    if (type(status) is not bytes or not 1 <= len(status) <= 4096
            or type(signature) is not bytes or not 8 <= len(signature) <= 72):
        raise ValueError('C11_HOST_POLICY_RELAY_REPLY_SHAPE')
    reply = frame(dict(schema='C11_FRESH_POLICY_CONSUME_REPLY_V1' if consumes else 'C11_POLICY_REPLY_V1',
                       status=status.hex(), signature=signature.hex()))
    blocking = os.get_blocking(reply_fd)
    os.set_blocking(reply_fd, False)
    try:
        while reply:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([], [reply_fd], [], left)[1]:
                raise TimeoutError('C11_HOST_POLICY_RELAY_REPLY_TIMEOUT')
            try:
                written = os.write(reply_fd, reply)
            except BlockingIOError:
                continue
            if written <= 0:
                raise OSError('C11_HOST_POLICY_RELAY_REPLY_WRITE')
            reply = reply[written:]
    finally:
        os.set_blocking(reply_fd, blocking)


def _darwin_peer_ids(sock):
    import ctypes
    import sys
    if sys.platform != 'darwin':
        raise OSError('C11_HOST_SYSTEM_PROVIDER_MACOS_REQUIRED')
    call=ctypes.CDLL('/usr/lib/libSystem.B.dylib',use_errno=True).getpeereid
    call.argtypes=(ctypes.c_int,ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(ctypes.c_uint32))
    call.restype=ctypes.c_int
    uid,gid=ctypes.c_uint32(),ctypes.c_uint32()
    if call(sock.fileno(),ctypes.byref(uid),ctypes.byref(gid)):
        raise OSError(ctypes.get_errno(),'C11_HOST_POLICY_PEER_UNVERIFIED')
    return uid.value,gid.value


def _query_system_provider(sock, challenge, digest, peer_ids):
    if peer_ids(sock)[0]!=0:
        raise PermissionError('C11_HOST_POLICY_PEER_NOT_SYSTEM')
    if not all(type(x) is str and _HASH.fullmatch(x) for x in (challenge,digest)):
        raise ValueError('C11_HOST_POLICY_RELAY_PROBE_FORMAT')
    deadline=time.monotonic()+2
    sock.settimeout(2)
    sock.sendall(frame(dict(schema='C11_POLICY_PROBE_V1',challenge=challenge,receipt_sha256=digest)))
    raw=bytearray()
    while len(raw)<8448 and b'\n' not in raw:
        remaining=deadline-time.monotonic()
        if remaining<=0:
            raise TimeoutError('C11_HOST_SYSTEM_PROVIDER_TIMEOUT')
        sock.settimeout(remaining)
        packet=sock.recv(min(1024,8448-len(raw)))
        if not packet:
            break
        raw.extend(packet)
    try:
        response=json.loads(raw)
        if (type(response) is not dict or set(response)!={'schema','status','signature'}
                or response['schema']!='C11_POLICY_REPLY_V1' or frame(response)!=raw):
            raise ValueError
        s,g=response['status'],response['signature']
        if not (type(s) is str and type(g) is str and 2<=len(s)<=8192 and 16<=len(g)<=144
                and re.fullmatch(r'(?:[a-f0-9]{2})+',s) and re.fullmatch(r'(?:[a-f0-9]{2})+',g)):
            raise ValueError
        return bytes.fromhex(s),bytes.fromhex(g)
    except (ValueError,UnicodeError,TypeError) as exc:
        raise ValueError('C11_HOST_SYSTEM_PROVIDER_RESPONSE_INVALID') from exc


def mac_system_policy_provider(challenge, digest):
    """Relay to the installed Mac system service; never enroll or issue itself."""
    import socket
    import sys
    if sys.platform != 'darwin':
        raise OSError('C11_HOST_SYSTEM_PROVIDER_MACOS_REQUIRED')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(2)
        s.connect(_MAC_SOCKET_PATH)
        return _query_system_provider(s,challenge,digest,_darwin_peer_ids)


def connect_mac_policy(receipt, signature, *, expected, release_key, policy_key,
                       verify_ticket, verify_witness, clock):
    """Contact the actual installed endpoint for exactly one fresh proof.

    This is a connection check only. The verified ticket and independent
    pinned keys and verifiers must come from the protected host. No subprocess
    starts a worker, no credential is created, and no status is cached.
    """
    from hashlib import sha256
    from secrets import token_hex

    if (type(receipt) is not bytes or not 1 <= len(receipt) <= 8192
            or type(signature) is not bytes or not 8<=len(signature)<=72
            or type(expected) is not dict
            or verify_ticket(receipt,signature,release_key,dict(expected),clock()) is not True):
        raise PermissionError('C11_MAC_POLICY_CONNECTION_RELEASE_DENIED')
    digest = sha256(receipt).hexdigest()
    challenge = token_hex(32)
    try:
        status,proof = mac_system_policy_provider(challenge,digest)
    except (OSError,ValueError) as exc:
        raise PermissionError('C11_MAC_POLICY_ENDPOINT_UNAVAILABLE') from exc
    if verify_witness(receipt,signature,release_key,dict(expected),challenge,status,proof,
                      policy_key,clock()) is not True:
        raise PermissionError('C11_MAC_POLICY_CONNECTION_WITNESS_DENIED')
    return 'C11_MAC_POLICY_CONNECTED_NOT_STARTED',digest


class MacStandingAttachSession:
    """Bind one inspected candidate's attach pipes to the real Mac service.

    The caller must own the exact Docker session and pass the independently
    verified release receipt digest. A failed frame aborts that caller's
    startup; this object neither launches, signs, nor changes a service.
    The worker, not the relay, owns the sequence of native lock checks.
    """

    def __init__(self, receipt_sha256):
        if type(receipt_sha256) is not str or not _HASH.fullmatch(receipt_sha256):
            raise PermissionError('C11_HOST_POLICY_ATTACH_BINDING')
        self._receipt_sha256 = receipt_sha256
        self._seen = set()

    def forward(self, request_fd, reply_fd):
        self._exchange(request_fd, reply_fd, 5, False)

    def _forward_if_open(self, request_fd, reply_fd, time_left):
        return self._exchange(request_fd, reply_fd, min(time_left, 5), True)

    def _exchange(self, request_fd, reply_fd, timeout, allow_eof):
        def from_mac(challenge, receipt_sha256):
            if receipt_sha256 != self._receipt_sha256 or challenge in self._seen:
                raise PermissionError('C11_HOST_POLICY_ATTACH_BINDING')
            self._seen.add(challenge)
            return mac_system_policy_provider(challenge, receipt_sha256)

        return relay_policy_exchange(request_fd, reply_fd, from_mac, timeout_s=timeout,
                                     allow_clean_eof=allow_eof)

    def await_native_run(self, request_fd, reply_fd, diagnostic_fd, *, timeout_s=45):
        """Drive the already inspected attach session, never start a container.

        Return only the native run-entry evidence on this attach. The caller
        still owns process liveness, continuous diagnostics and real-close
        acceptance. This is not authorization or rollout success.
        """
        if len({request_fd, reply_fd, diagnostic_fd}) != 3 or not 0 < timeout_s <= 60:
            raise ValueError('C11_HOST_ATTACH_INPUT_INVALID')
        deadline = time.monotonic() + timeout_s
        logs = b''
        active = [request_fd, diagnostic_fd]
        while diagnostic_fd in active:
            left = deadline - time.monotonic()
            if left <= 0 or not (ready := select.select(active, [], [], left)[0]):
                break
            if request_fd in ready:
                # EOF is only a closed request channel, never native readiness.
                if self._forward_if_open(request_fd, reply_fd, left) is False:
                    active.remove(request_fd)
            if diagnostic_fd in ready:
                data = os.read(diagnostic_fd, 8192)
                if not data:
                    break
                chunks = (logs + data).split(b'\n')
                logs = chunks.pop()
                if len(logs) > 8192:
                    raise ValueError('C11_HOST_STARTUP_DIAGNOSTIC_FRAME')
                states = []
                for line in chunks:
                    if not line.startswith(b'{"schema":"c11-reviewed-startup-info-v1",'):
                        continue
                    try:
                        event = json.loads(line)
                    except (UnicodeError, ValueError) as exc:
                        raise ValueError('C11_HOST_STARTUP_DIAGNOSTIC_FRAME') from exc
                    if (type(event) is not dict or set(event) != {'schema', 'state'}
                            or type(event['state']) is not str or frame(event) != line+b'\n'):
                        raise ValueError('C11_HOST_STARTUP_DIAGNOSTIC_FRAME')
                    states.append(event['state'])
                if any(k.startswith('PAPER_STARTUP_REFUSED') or k == 'NATIVE_PAPER_RUN_RETURNED'
                       for k in states):
                    raise RuntimeError('C11_HOST_NATIVE_START_REFUSED')
                if 'NATIVE_RUN_ENTERED' in states:
                    if not self._seen or states.count('NATIVE_RUN_ENTERED') != 1 or time.monotonic() > deadline:
                        raise ValueError('C11_HOST_STARTUP_DIAGNOSTIC_FRAME')
                    return 'NATIVE_RUN_ENTERED'
        raise RuntimeError('C11_HOST_NATIVE_RUN_NOT_ENTERED')


class FreshEpochAttachSession(MacStandingAttachSession):
    """Drive the separately reviewed fresh attach, never create or start it.

    The qualified bootstrap supplies an independent readback of this exact
    attached OCI/config/volume identity. Request frames never supply trust.
    """
    def __init__(self, receipt_sha256, *, broker, approved_binding, read_binding):
        from copy import deepcopy
        super().__init__(receipt_sha256)
        expected={'container_id','runtime_image','new_volume_identity','publication_binding'}
        if (type(approved_binding) is not dict or set(approved_binding)!=expected
                or any(type(approved_binding[k]) is not str or not _HASH.fullmatch(approved_binding[k])
                       for k in expected-{'runtime_image'})
                or not re.fullmatch(r'sha256:[a-f0-9]{64}',approved_binding.get('runtime_image',''))):
            raise PermissionError('C11_HOST_FRESH_ATTACH_BINDING')
        self._broker=broker
        self._binding=deepcopy(approved_binding)
        self._read_binding=read_binding
        self._probe=None
        self._require_binding()

    def _require_binding(self):
        if self._read_binding()!=self._binding:
            raise PermissionError('C11_HOST_FRESH_ATTACH_BINDING')

    def __call__(self,challenge,digest):
        self._require_binding()
        if self._probe is not None or self._seen or digest!=self._receipt_sha256:
            raise PermissionError('C11_HOST_FRESH_ATTACH_BINDING')
        response=self._broker(challenge,digest)
        self._require_binding()
        self._probe=challenge
        return response

    def consume_signed(self,challenge,digest,nonce,volume,scope):
        self._require_binding()
        if (challenge!=self._probe or self._seen or digest!=self._receipt_sha256
                or volume!=self._binding['new_volume_identity']):
            raise PermissionError('C11_HOST_FRESH_ATTACH_BINDING')
        response=self._broker.consume_signed(challenge,digest,nonce,volume,scope)
        self._require_binding()
        # The inherited diagnostic gate only opens after committed consume,
        # not on the liveness probe or on a worker's unsupported readiness.
        self._seen.add(challenge)
        return response

    def _exchange(self,request_fd,reply_fd,timeout,allow_eof):
        return relay_fresh_policy_exchange(request_fd,reply_fd,self,timeout_s=timeout,
                                           allow_clean_eof=allow_eof)

    def await_native_run(self,request_fd,reply_fd,diagnostic_fd,*,timeout_s=45):
        self._require_binding()
        result=super().await_native_run(request_fd,reply_fd,diagnostic_fd,timeout_s=timeout_s)
        self._require_binding()
        return result


def serve_policy_connection(sock, *, allowed_uid, verified_receipt, issue, peer_ids=_darwin_peer_ids):
    """Serve one connected request using independently supplied release and policy authorities.

    This is not a listener, enroller, or signer. Never derive the admitted UID,
    verified receipt set, or issuer from client input. The issuer must enforce
    the current policy and its own deadline; this adapter never grants access.
    """
    if type(allowed_uid) is not int or allowed_uid <= 0 or peer_ids(sock)[0] != allowed_uid:
        raise PermissionError('C11_HOST_POLICY_PEER_DENIED')
    deadline = time.monotonic() + 2
    raw = bytearray()
    while len(raw) < 256 and b'\n' not in raw:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('C11_HOST_POLICY_RECEIVER_TIMEOUT')
        sock.settimeout(remaining)
        packet = sock.recv(256 - len(raw))
        if not packet:
            break
        raw.extend(packet)
    try:
        doc = json.loads(raw)
        if (type(doc) is not dict or set(doc) != _FIELDS or frame(doc) != raw
                or doc['schema'] != 'C11_POLICY_PROBE_V1'
                or not all(type(doc[k]) is str and _HASH.fullmatch(doc[k])
                           for k in ('challenge', 'receipt_sha256'))):
            raise ValueError
    except (UnicodeError, ValueError) as exc:
        raise ValueError('C11_HOST_POLICY_RELAY_PROBE_FORMAT') from exc
    digest = doc['receipt_sha256']
    if verified_receipt(digest) is not True:
        raise PermissionError('C11_HOST_POLICY_RECEIPT_DENIED')
    status, signature = issue(doc['challenge'], digest)
    if (type(status) is not bytes or not 1 <= len(status) <= 4096
            or type(signature) is not bytes or not 8 <= len(signature) <= 72):
        raise ValueError('C11_HOST_POLICY_RELAY_REPLY_SHAPE')
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('C11_HOST_POLICY_RECEIVER_TIMEOUT')
    sock.settimeout(remaining)
    sock.sendall(frame(dict(schema='C11_POLICY_REPLY_V1', status=status.hex(), signature=signature.hex())))


def serve_policy_listener_once(listener, *, expected_address, allowed_uid,
                               verified_receipt, issue, peer_ids=_darwin_peer_ids):
    """Handle one request on a pre-opened, uniquely identified local listener."""
    import socket

    if (listener.family != socket.AF_UNIX
            or listener.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_STREAM
            or os.path.realpath(listener.getsockname()) != os.path.realpath(expected_address)):
        raise PermissionError('C11_HOST_POLICY_LISTENER_MISMATCH')
    listener.settimeout(2)
    client, _ = listener.accept()
    with client:
        serve_policy_connection(client, allowed_uid=allowed_uid,
            verified_receipt=verified_receipt, issue=issue, peer_ids=peer_ids)


def _mac_activated_policy_listener():
    """Serve a request on the fixed socket supplied by launchd, never bind it ourselves.

    The installed executable must supply independent protected capabilities.
    This entry point grants no policy and cannot register or install a daemon.
    """
    import ctypes
    import socket
    import sys

    if sys.platform != 'darwin' or os.geteuid() != 0:
        raise PermissionError('C11_HOST_POLICY_SYSTEM_SERVICE_REQUIRED')
    lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
    get_sockets = lib.launch_activate_socket
    fd_array_type = ctypes.POINTER(ctypes.c_int)
    get_sockets.argtypes = (ctypes.c_char_p, ctypes.POINTER(fd_array_type),
                            ctypes.POINTER(ctypes.c_size_t))
    get_sockets.restype = ctypes.c_int
    lib.free.argtypes = (ctypes.c_void_p,)
    lib.free.restype = None
    fds = fd_array_type()
    count = ctypes.c_size_t()
    result = get_sockets(_MAC_SOCKET_NAME.encode('ascii'), ctypes.byref(fds), ctypes.byref(count))
    if result != 0:
        raise OSError(result, 'C11_HOST_POLICY_SOCKET_ACTIVATION_FAILED')
    try:
        if not fds or count.value != 1:
            if fds:
                for i in range(count.value):
                    os.close(fds[i])
            raise PermissionError('C11_HOST_POLICY_LISTENER_MISMATCH')
        fd = fds[0]
    finally:
        if fds:
            lib.free(fds)
    try:
        os.set_inheritable(fd, False)
        listener = socket.socket(fileno=fd)
    except BaseException:
        os.close(fd)
        raise
    return listener


def serve_mac_launchd_policy_once(*, allowed_uid, verified_receipt, issue):
    with _mac_activated_policy_listener() as listener:
        serve_policy_listener_once(listener, expected_address=_MAC_SOCKET_PATH,
            allowed_uid=allowed_uid, verified_receipt=verified_receipt, issue=issue)


def _assert_darwin_no_extended_acl(fd):
    import ctypes
    import errno
    lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    lib.acl_get_fd_np.argtypes = (ctypes.c_int, ctypes.c_int)
    lib.acl_get_fd_np.restype = ctypes.c_void_p
    lib.acl_free.argtypes = (ctypes.c_void_p,)
    acl = lib.acl_get_fd_np(fd, 0x100)  # ACL_TYPE_EXTENDED from sys/acl.h
    if acl:
        lib.acl_free(acl)
        raise PermissionError('C11_HOST_POLICY_STORAGE_UNTRUSTED')
    if ctypes.get_errno() != errno.ENOENT:
        raise PermissionError('C11_HOST_POLICY_STORAGE_UNTRUSTED')


def _read_protected_bytes(base_fd, parts, uid, check_acl, *, limit):
    """Read one bounded snapshot through verified directory descriptors."""
    import stat

    def check(fd, kind):
        s = os.fstat(fd)
        if not kind(s.st_mode) or s.st_uid != uid or s.st_mode & 0o022:
            raise PermissionError('C11_HOST_POLICY_STORAGE_UNTRUSTED')
        check_acl(fd)
        return s

    if not parts or any(type(p) is not str or not p or p in ('.', '..') or '/' in p for p in parts):
        raise ValueError('C11_HOST_POLICY_STORAGE_INVALID')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    directory = os.dup(base_fd)
    try:
        check(directory, stat.S_ISDIR)
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
            check(directory, stat.S_ISDIR)
        fd = os.open(parts[-1], flags, dir_fd=directory)
        try:
            before = check(fd, stat.S_ISREG)
            if before.st_nlink != 1 or not 1 <= before.st_size <= limit:
                raise PermissionError('C11_HOST_POLICY_STORAGE_UNTRUSTED')
            raw = bytearray()
            while len(raw) <= limit:
                packet = os.read(fd, limit + 1 - len(raw))
                if not packet:
                    break
                raw.extend(packet)
            after = check(fd, stat.S_ISREG)
            if (len(raw) != before.st_size
                    or (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_nlink)
                    != (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_nlink)):
                raise PermissionError('C11_HOST_POLICY_STORAGE_UNTRUSTED')
        finally:
            os.close(fd)
    finally:
        os.close(directory)
    return bytes(raw)


def _read_protected_policy(base_fd, parts, uid, check_acl=lambda _: None):
    raw = _read_protected_bytes(base_fd, parts, uid, check_acl, limit=1024)
    try:
        doc = json.loads(raw)
        if (type(doc) is not dict or frame(doc) != raw
                or set(doc) != {'schema', 'state', 'policy_revision', 'ledger_digest', 'scope_digest'}
                or doc['schema'] != 'PAPER_LAUNCH_POLICY_V1' or doc['state'] not in ('active', 'revoked')
                or type(doc['policy_revision']) is not int or doc['policy_revision'] <= 0
                or not all(type(doc[k]) is str and _HASH.fullmatch(doc[k])
                           for k in ('ledger_digest', 'scope_digest'))):
            raise ValueError
    except (ValueError, TypeError, UnicodeError) as exc:
        raise ValueError('C11_HOST_POLICY_STORAGE_INVALID') from exc
    return doc



def prepare_verified_staged_release(receipt, signature, *, expected, release_key,
                                    now_ms, verify_ticket):
    """Encode an already signed, independently verified paper release proposal.

    The caller supplies the enrolled verifier/key and separately checked bindings.
    No signer is called and no file is published. The Mac service must still
    independently verify the bytes and current policy; output is not consent.
    """
    if (type(receipt) is not bytes or not 1 <= len(receipt) <= 8192
            or type(signature) is not bytes or not 8 <= len(signature) <= 72
            or type(expected) is not dict or type(now_ms) is not int):
        raise PermissionError('C11_HOST_POLICY_RELEASE_NOT_VERIFIED')
    bindings = expected.copy()
    if verify_ticket(receipt, signature, release_key, bindings, now_ms) is not True:
        raise PermissionError('C11_HOST_POLICY_RELEASE_NOT_VERIFIED')
    packet = frame(dict(schema='C11_MAC_STAGED_RELEASE_V1', ticket=receipt.hex(),
                        signature=signature.hex(), expected=bindings))
    if len(packet) > 18_000:
        raise PermissionError('C11_HOST_POLICY_RELEASE_NOT_VERIFIED')
    return packet


def _read_protected_staged_release(base_fd, parts, uid, check_acl=lambda _: None):
    """Load a proposed release, not a key, signer, authorization, or launch command."""
    raw = _read_protected_bytes(base_fd, parts, uid, check_acl, limit=18_000)
    try:
        d = json.loads(raw)
        if (type(d) is not dict or frame(d) != raw
                or set(d) != {'schema', 'ticket', 'signature', 'expected'}
                or d['schema'] != 'C11_MAC_STAGED_RELEASE_V1'
                or type(d['expected']) is not dict or not d['expected']):
            raise ValueError
        ticket, sig = d['ticket'], d['signature']
        if (type(ticket) is not str or type(sig) is not str
                or not 2 <= len(ticket) <= 16_384 or not 16 <= len(sig) <= 144
                or not re.fullmatch(r'(?:[0-9a-f]{2})+', ticket)
                or not re.fullmatch(r'(?:[0-9a-f]{2})+', sig)):
            raise ValueError
        return bytes.fromhex(ticket), bytes.fromhex(sig), d['expected']
    except (TypeError, ValueError, UnicodeError, RecursionError) as e:
        raise ValueError('C11_HOST_POLICY_STAGED_RELEASE_INVALID') from e


def _make_native_signature_checker(executable):
    """Return the installed CryptoKit raw signature checker."""
    import subprocess
    def valid(pin, signature, message):
        if type(signature) is not bytes or not 8 <= len(signature) <= 72:
            return False
        packet = frame(dict(pin=pin.hex(), signature=signature.hex(),
                            message=message.hex()))[:-1]
        try:
            result = subprocess.run([executable], input=packet, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=3, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return (result.returncode == 0
                and result.stdout == b'C11_MAC_SIGNATURE_VALID_NOT_AUTHORIZATION\n')

    return valid


def _make_native_ticket_verifier(executable):
    """Bind the shared receipt rules to the installed CryptoKit adapter."""
    from standing_release_receipt import verify_with_signature
    check = _make_native_signature_checker(executable)

    def verify(data, signature, pin, expected, now_ms):
        return verify_with_signature(data, signature, pin, expected, now_ms,
                                     verify_signature=check)

    return verify


def serve_mac_protected_staged_release_once(*, release_key, allowed_uid, sign_policy,
                                           expected_verifier_sha256, accepted_client=None):
    """Start only the authorization socket handler using independently supplied enrollment."""
    import sys
    from hashlib import sha256

    if sys.platform != 'darwin' or os.geteuid() != 0:
        raise PermissionError('C11_HOST_POLICY_SYSTEM_SERVICE_REQUIRED')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        base = ('private', 'var', 'db', 'paper-release')
        receipt, signature, expected = _read_protected_staged_release(
            fd, base + ('staged.json',), 0, _assert_darwin_no_extended_acl)
        verifier_parts = base + ('bin', 'verify-pinned-signature')
        verifier = _read_protected_bytes(fd, verifier_parts, 0, _assert_darwin_no_extended_acl,
                                         limit=4 * 1024 * 1024)
        if sha256(verifier).hexdigest() != expected_verifier_sha256:
            raise PermissionError('C11_HOST_POLICY_VERIFIER_IDENTITY_DENIED')
        verify_ticket = _make_native_ticket_verifier('/' + '/'.join(verifier_parts))
    finally:
        os.close(fd)
    if accepted_client is None:
        serve_enrolled_mac_paper_release_once(receipt, signature, expected=expected,
            release_key=release_key, allowed_uid=allowed_uid,
            verify_ticket=verify_ticket, sign_policy=sign_policy)
        return
    import time
    digest = sha256(receipt).hexdigest()
    respond = bind_verified_policy_responder(receipt,signature,expected=expected,
        release_key=release_key,read_policy=read_mac_admin_paper_policy,verify_ticket=verify_ticket,
        sign_policy=sign_policy,now_ms=lambda:time.time_ns()//1_000_000)
    serve_policy_connection(accepted_client,allowed_uid=allowed_uid,
        verified_receipt=lambda request_digest: request_digest==digest,issue=respond)


def read_mac_admin_paper_policy():
    """Read an independently enrolled Mac policy. Never create it or authorize a release."""
    import sys
    if sys.platform != 'darwin':
        raise OSError('C11_HOST_SYSTEM_PROVIDER_MACOS_REQUIRED')
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        return _read_protected_policy(fd, ('private', 'var', 'db', 'paper-release', 'standing.json'),
                                      0, _assert_darwin_no_extended_acl)
    finally:
        os.close(fd)


def fresh_paper_policy_issuer(read_policy, lookup_verified_release, issue_witness):
    """Compose independently bound capabilities; never load them from the probe.

    lookup_verified_release must return expected bindings only after verifying
    the exact unexpired signed release and its independently pinned evidence.
    issue_witness is an existing separately trusted authority, not supplied here.
    No policy value or response is cached across invocations.
    """
    from hashlib import sha256
    keys = ('policy_revision', 'ledger_digest', 'scope_digest')

    def issue(challenge, receipt_sha256):
        if not all(type(v) is str and _HASH.fullmatch(v) for v in (challenge, receipt_sha256)):
            raise ValueError('C11_HOST_POLICY_RELAY_PROBE_FORMAT')
        expected = lookup_verified_release(receipt_sha256)
        if type(expected) is not dict:
            raise PermissionError('C11_HOST_POLICY_BINDING_DENIED')
        policy = read_policy()  # Re-read after release lookup, immediately before issuance.
        if (type(policy) is not dict or policy.get('state') != 'active'
                or policy.get('schema') != 'PAPER_LAUNCH_POLICY_V1'
                or type(expected.get('policy_revision')) is not int
                or any(k not in expected or policy.get(k) != expected[k] for k in keys)
                or sha256(frame(policy)).hexdigest() != expected.get('policy_digest')):
            raise PermissionError('C11_HOST_POLICY_BINDING_DENIED')
        return issue_witness(challenge, receipt_sha256, dict(expected))

    return issue


def bind_verified_policy_responder(receipt, signature, *, expected, release_key,
                                   read_policy, verify_ticket, sign_policy, now_ms):
    """Turn one independently validated staged release into a narrowly scoped responder."""
    from hashlib import sha256

    denied = 'C11_HOST_POLICY_BINDING_DENIED'
    if (type(receipt) is not bytes or not 1 <= len(receipt) <= 8192
            or type(signature) is not bytes or not 8 <= len(signature) <= 72
            or type(expected) is not dict):
        raise PermissionError(denied)
    pinned = dict(expected)
    receipt_digest = sha256(receipt).hexdigest()

    def lookup(digest):
        if digest != receipt_digest or verify_ticket(receipt, signature, release_key,
                                                      dict(pinned), now_ms()) is not True:
            return None
        return dict(pinned)

    def witness(challenge, digest, binding):
        observed = now_ms()
        doc = json.loads(receipt)
        expires = min(doc['expires_ms'], observed + 30_000)
        if not doc['issued_ms'] <= observed < expires:
            raise PermissionError(denied)
        status = frame(dict(schema='C11_PAPER_CURRENT_POLICY_V1', state='active',
                            policy_revision=binding['policy_revision'],
                            policy_digest=binding['policy_digest'], receipt_sha256=digest,
                            challenge=challenge, observed_ms=observed, expires_ms=expires))[:-1]  # Inner witness is canonical bytes; only the outer socket frame has LF.
        signature_bytes = sign_policy(status)
        # Signing may block on the independent provider. Do not deliver a status
        # for a policy that changed while that call was in progress.
        current_policy = read_policy()
        if (type(signature_bytes) is not bytes or not 8 <= len(signature_bytes) <= 72
                or type(current_policy) is not dict or current_policy.get('state') != 'active'
                or sha256(frame(current_policy)).hexdigest() != binding['policy_digest']
                or not observed <= now_ms() < expires):
            raise PermissionError(denied)
        return status, signature_bytes

    return fresh_paper_policy_issuer(read_policy, lookup, witness)


def serve_enrolled_mac_paper_release_once(receipt, signature, *, expected, release_key,
                                          allowed_uid, verify_ticket, sign_policy):
    """Join launchd, the protected active policy and the independently enrolled signer.

    A trusted service bootstrap must provide the already-verified release binding,
    pin and policy signer; none come from the client's socket message.
    """
    import time
    from hashlib import sha256

    respond = bind_verified_policy_responder(receipt, signature, expected=expected,
        release_key=release_key, read_policy=read_mac_admin_paper_policy,
        verify_ticket=verify_ticket, sign_policy=sign_policy,
        now_ms=lambda: time.time_ns() // 1_000_000)
    digest = sha256(receipt).hexdigest()
    serve_mac_launchd_policy_once(allowed_uid=allowed_uid,
        verified_receipt=lambda request_digest: request_digest == digest, issue=respond)


def bind_verified_fresh_epoch_broker(receipt, signature, *, expected, read_policy,
                                     verify_ticket, sign_policy, now_ms, open_registry):
    """Protected host responder for a single independently reviewed fresh scope.

    Load callbacks only at trusted bootstrap: the wire can supply a challenge
    and ticket identity, never a key, pathname, binding or authority. The
    registry is pre-provisioned and shared across accounts; never create an
    authority store on demand. Consumption is separate from witness issuance.
    """
    from contextlib import closing
    from copy import deepcopy
    from hashlib import sha256
    import sqlite3
    from threading import RLock
    from independent_release_review import digest

    denied='C11_HOST_FRESH_EPOCH_AUTHORITY_DENIED'
    purpose='paper_only_fresh_epoch'
    if (type(receipt) is not bytes or not 1<=len(receipt)<=8192
            or type(signature) is not bytes or not 8<=len(signature)<=72
            or type(expected) is not dict):
        raise PermissionError(denied)
    pinned=deepcopy(expected)
    ticket_hash=sha256(receipt).hexdigest()
    try:
        doc=json.loads(receipt)
        scope_hash=digest(pinned['scope'])
        volume=pinned['scope']['new_volume_identity']
        nonce=pinned['owner_nonce']
        if (frame(doc)[:-1]!=receipt or doc['schema']!='C11_PAPER_FRESH_EPOCH_RELEASE_V1'
                or doc['operation']!=purpose or doc['owner_nonce']!=nonce or doc['scope_digest']!=scope_hash
                or not all(type(x) is str and _HASH.fullmatch(x) for x in (volume,nonce,scope_hash))):
            raise ValueError
    except (TypeError,KeyError,ValueError) as exc:
        raise PermissionError(denied) from exc

    def demand_current():
        now=now_ms()
        if (type(now) is not int or not doc['issued_ms']<=now<doc['expires_ms']
                or verify_ticket(receipt,signature,deepcopy(pinned),now) is not True):
            raise PermissionError(denied)
        policy=read_policy()
        if (type(policy) is not dict or policy.get('schema')!='C11_PAPER_FRESH_EPOCH_OWNER_INTENT_V1'
                or policy.get('operation')!=purpose or policy.get('state')!='active'
                or policy.get('owner_nonce')!=nonce or policy.get('scope_digest')!=scope_hash
                or policy.get('policy_revision')!=pinned['policy_revision']
                or not policy['starts_ms']<=now<policy['expires_ms']
                or digest(policy)!=pinned['policy_digest']):
            raise PermissionError(denied)
        return now,min(doc['expires_ms'],policy['expires_ms'],now+5000)

    def demand_unused(db):
        if db.execute('SELECT 1 FROM spent_fresh_epoch WHERE nonce=? OR volume=?',
                      (nonce,volume)).fetchone() is not None:
            raise PermissionError(denied)

    class BoundBroker:
        def __init__(self):
            self._lock=RLock()
            self._pending=None

        def __call__(self,challenge,digest_requested):
            if type(challenge) is not str or not _HASH.fullmatch(challenge) or digest_requested!=ticket_hash:
                raise PermissionError(denied)
            with self._lock:
                self._pending=None
                observed,expires=demand_current()
                try:
                    with closing(open_registry()) as db:
                        demand_unused(db)
                    status=frame(dict(schema='C11_PAPER_FRESH_EPOCH_CURRENT_POLICY_V1',
                        operation=purpose,state='active',owner_nonce=nonce,ticket_sha256=ticket_hash,
                        challenge=challenge,observed_ms=observed,expires_ms=expires))[:-1]
                    signed=sign_policy(status)
                    now,_=demand_current()
                    if not (observed<=now<expires and type(signed) is bytes and 8<=len(signed)<=72):
                        raise PermissionError(denied)
                    with closing(open_registry()) as db:
                        demand_unused(db)
                except sqlite3.Error as exc:
                    raise PermissionError(denied) from exc
                self._pending=(challenge,expires)
                return status,signed

        def consume(self,*args):
            self.consume_signed(*args)
            return True

        def consume_signed(self,challenge,digest_requested,nonce_requested,volume_requested,scope_requested):
            with self._lock:
                pending,self._pending=self._pending,None
                if (pending is None or challenge!=pending[0]
                        or (digest_requested,nonce_requested,volume_requested,scope_requested)
                            !=(ticket_hash,nonce,volume,scope_hash)):
                    raise PermissionError(denied)
                try:
                    with closing(open_registry()) as db:
                        db.execute('BEGIN IMMEDIATE')
                        now,_=demand_current()
                        if not now<pending[1]:
                            raise PermissionError(denied)
                        demand_unused(db)
                        status=frame(dict(schema='C11_PAPER_FRESH_EPOCH_CONSUMED_V1',operation=purpose,
                            owner_nonce=nonce,ticket_sha256=ticket_hash,new_volume_identity=volume,
                            scope_digest=scope_hash,challenge=challenge,at_ms=now))[:-1]
                        signed=sign_policy(status)
                        checked,_=demand_current()
                        if (not now<=checked<pending[1] or type(signed) is not bytes
                                or not 8<=len(signed)<=72):
                            raise PermissionError(denied)
                        db.execute('INSERT INTO spent_fresh_epoch (nonce,ticket,volume,scope) VALUES (?,?,?,?)',
                                   (nonce,ticket_hash,volume,scope_hash))
                        db.commit()
                except sqlite3.Error as exc:
                    raise PermissionError(denied) from exc
                return status,signed

        def serve(self,accepted_client,*,allowed_uid):
            return serve_policy_connection(accepted_client,allowed_uid=allowed_uid,
                verified_receipt=lambda offered:offered==ticket_hash,issue=self)

    return BoundBroker()


def check_mac_helper_package(plist_bytes, helper_bytes, *, expected_sha256, verified_code_identity):
    """Preflight proposed bundle bytes; never register, start, or grant policy.

    The verifier of the installed package must supply the expected hash and the
    platform code-identity verdict independently of the candidate package.
    """
    from hashlib import sha256
    import plistlib
    from xml.parsers.expat import ExpatError

    class UniqueKeys(dict):
        def __setitem__(self, key, value):
            if key in self:
                raise ValueError('duplicate plist key')
            super().__setitem__(key, value)

    if type(plist_bytes) is not bytes or not 1 <= len(plist_bytes) <= 4096:
        raise ValueError('C11_HOST_POLICY_PACKAGE_SPEC_DENIED')
    try:
        spec = plistlib.loads(plist_bytes, fmt=plistlib.FMT_XML, dict_type=UniqueKeys)
    except (ValueError, TypeError, OverflowError, ExpatError, plistlib.InvalidFileException) as exc:
        raise ValueError('C11_HOST_POLICY_PACKAGE_SPEC_DENIED') from exc
    if (type(spec) is not UniqueKeys or spec != expected_mac_policy_service_spec()
            or spec['RunAtLoad'] is not False
            or type(spec['Sockets'][_MAC_SOCKET_NAME]['SockPathMode']) is not int):
        raise ValueError('C11_HOST_POLICY_PACKAGE_SPEC_DENIED')
    if (verified_code_identity is not True
            or type(expected_sha256) is not str or not _HASH.fullmatch(expected_sha256)
            or type(helper_bytes) is not bytes or not 1 <= len(helper_bytes) <= 32 * 1024 * 1024
            or sha256(helper_bytes).hexdigest() != expected_sha256):
        raise PermissionError('C11_HOST_POLICY_PACKAGE_IDENTITY_DENIED')
    return 'PACKAGE_VERIFIED_NOT_ENROLLED'


def _mac_helper_requirement(identifier, team):
    """Construct only the independently pinned Developer ID Application profile."""
    if (type(identifier) is not str or len(identifier) > 127
            or not re.fullmatch(r'[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+', identifier)
            or type(team) is not str or not re.fullmatch(r'[A-Z0-9]{10}', team)):
        raise ValueError('C11_MAC_HELPER_TRUST_PIN_INVALID')
    # Apple TN3127: Developer ID issuer, Application leaf (not Installer),
    # plus independent identifier and Team ID.
    return ('identifier "' + identifier + '" and anchor apple generic'
            ' and certificate 1[field.1.2.840.113635.100.6.2.6] exists'
            ' and certificate leaf[subject.OU] = "' + team + '"'
            ' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists')


def darwin_verify_helper_code_identity(path, *, expected_identifier, expected_team):
    """Read-only Developer ID preflight for an independently managed path.

    Returns no authorization. This is not a substitute for verifying the live
    service peer, protected storage, enrollment, or the current release receipt.
    """
    import subprocess
    import sys

    if sys.platform != 'darwin':
        raise OSError('C11_HOST_SYSTEM_PROVIDER_MACOS_REQUIRED')
    if type(path) is not str or not os.path.isabs(path) or os.path.normpath(path) != path:
        raise ValueError('C11_MAC_HELPER_TRUST_PIN_INVALID')
    requirement = _mac_helper_requirement(expected_identifier, expected_team)
    result = subprocess.run(
        ['/usr/bin/codesign', '--verify', '--strict', '--all-architectures',
         '--test-requirement=='+requirement, '--', path],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=5, check=False,
    )
    if result.returncode != 0:
        raise PermissionError('C11_HOST_POLICY_PACKAGE_IDENTITY_DENIED')
    return True


def _preflight_mac_helper_bundle(app_path, *, expected_sha256, expected_verifier_sha256,
                                 expected_signer_sha256, expected_payload_sha256, verify_bundle):
    """Read and attest a staged application without enrolling it."""
    import stat

    denied = 'C11_HOST_POLICY_PACKAGE_IDENTITY_DENIED'
    if (type(app_path) is not str or not app_path.endswith('.app')
            or not os.path.isabs(app_path) or app_path != os.path.realpath(app_path)):
        raise PermissionError(denied)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK

    def read(parts, limit, executable=False):
        fd = os.open(app_path, flags | os.O_DIRECTORY)
        try:
            for part in parts[:-1]:
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
            with os.fdopen(os.open(parts[-1], flags, dir_fd=fd), 'rb') as opened:
                a = os.fstat(opened.fileno())
                if (not stat.S_ISREG(a.st_mode) or a.st_nlink != 1
                        or not 1 <= a.st_size <= limit
                        or (executable and not a.st_mode & 0o111)):
                    raise PermissionError(denied)
                raw = opened.read(limit + 1)
                b = os.fstat(opened.fileno())
                key = lambda v: (v.st_dev, v.st_ino, v.st_mode, v.st_nlink,
                                 v.st_size, v.st_mtime_ns, v.st_ctime_ns)
                if len(raw) != a.st_size or key(a) != key(b):
                    raise PermissionError(denied)
                return raw, key(a)
        finally:
            os.close(fd)

    def snapshot():
        return (
            read(('Contents', 'Library', 'LaunchDaemons', 'org.pokadot.paper-release.plist'), 4096),
            read(('Contents', 'MacOS', 'paper-release-policy'), 32 * 1024 * 1024, True),
            read(('Contents', 'MacOS', 'verify-pinned-signature'), 4 * 1024 * 1024, True),
            read(('Contents', 'MacOS', 'sign-current-policy'), 4 * 1024 * 1024, True),
            read(('Contents', 'Resources', 'paper-policy.pyz'), 262144),
        )

    from hashlib import sha256
    before = snapshot()
    pins = (expected_verifier_sha256, expected_signer_sha256, expected_payload_sha256)
    if any(type(pin) is not str or not _HASH.fullmatch(pin)
           or sha256(part[0]).hexdigest() != pin for part, pin in zip(before[2:], pins, strict=True)):
        raise PermissionError(denied)
    verified = verify_bundle(app_path)
    if before != snapshot():
        raise PermissionError(denied)
    return check_mac_helper_package(before[0][0], before[1][0],
        expected_sha256=expected_sha256, verified_code_identity=verified)


def preflight_mac_helper_bundle(app_path, *, expected_sha256, expected_verifier_sha256,
                                expected_signer_sha256, expected_payload_sha256,
                                expected_identifier, expected_team):
    """Check actual staged bundle bytes and pinned publisher; never install or activate."""
    return _preflight_mac_helper_bundle(app_path, expected_sha256=expected_sha256,
        expected_verifier_sha256=expected_verifier_sha256,
        expected_signer_sha256=expected_signer_sha256, expected_payload_sha256=expected_payload_sha256,
        verify_bundle=lambda path: darwin_verify_helper_code_identity(path,
            expected_identifier=expected_identifier, expected_team=expected_team))


def prepare_standing_bootstrap(ticket, signature, *, expected, read_policy, verify_ticket,
                               history_quarantine, release_key, policy_key):
    """Render fixed mount bytes from independent trusted capabilities, no filesystem writes.

    The caller must own the enrolled public keys, current release verification
    and incumbent quarantine. This does not grant authority or create receipts.
    The container still verifies both signatures and the fresh policy twice.
    """
    from hashlib import sha256

    def key_ok(value):
        return type(value) is bytes and (len(value)==32 or (len(value)==65 and value[:1]==b'\x04'))

    error='C11_HOST_BOOTSTRAP_PREPARE_REFUSED'
    if (type(ticket) is not bytes or not 1<=len(ticket)<=8192
            or type(signature) is not bytes or not 8<=len(signature)<=72
            or not key_ok(release_key) or not key_ok(policy_key) or release_key==policy_key
            or type(expected) is not dict or type(expected.get('policy_revision')) is not int
            or not all(type(expected.get(k)) is str and _HASH.fullmatch(expected[k])
                       for k in ('ledger_digest','scope_digest','policy_digest','candidate_runtime'))
            or type(history_quarantine) is not tuple
            or any(type(entry) is not str or not entry for entry in history_quarantine)
            or len(set(history_quarantine))!=len(history_quarantine)):
        raise PermissionError(error)
    expected=dict(expected)
    if verify_ticket(ticket,signature,release_key,dict(expected)) is not True:
        raise PermissionError(error)
    policy=read_policy()
    if (type(policy) is not dict or policy.get('schema')!='PAPER_LAUNCH_POLICY_V1'
            or policy.get('state')!='active'
            or any(policy.get(k)!=expected[k] for k in ('policy_revision','ledger_digest','scope_digest'))
            or sha256(frame(policy)).hexdigest()!=expected['policy_digest']):
        raise PermissionError(error)
    # Container boot records are canonical without the wire protocol newline.
    anchor=frame(dict(schema='C11_STANDING_ENTRY_TRUST_V1',
                      release_public_key=release_key.hex(),policy_public_key=policy_key.hex(),
                      ledger_digest=expected['ledger_digest'],scope_digest=expected['scope_digest']))[:-1]
    attempt=frame(dict(schema='C11_STANDING_ENTRY_ENVELOPE_V1',ticket=ticket.hex(),
                       signature=signature.hex(),history_quarantine=history_quarantine))[:-1]
    if len(attempt)>24576:
        raise PermissionError(error)
    return anchor,attempt
