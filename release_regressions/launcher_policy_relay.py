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


def frame(doc):
    return json.dumps(doc, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n'


def relay_policy_exchange(request_fd, reply_fd, provider, *, timeout_s=2):
    if request_fd == reply_fd or not 0 < timeout_s <= 5:
        raise ValueError('C11_HOST_POLICY_RELAY_INVALID_ARGUMENT')
    deadline = time.monotonic() + timeout_s
    request = bytearray()
    while len(request) < 256:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([request_fd], [], [], left)[0]:
            raise TimeoutError('C11_HOST_POLICY_RELAY_PROBE_TIMEOUT')
        packet = os.read(request_fd, 256 - len(request))
        if not packet:
            raise ValueError('C11_HOST_POLICY_RELAY_PROBE_EOF')
        request.extend(packet)
        if b'\n' in packet:
            break
    if not request.endswith(b'\n') or request.count(b'\n') != 1:
        raise ValueError('C11_HOST_POLICY_RELAY_PROBE_FRAME')
    try:
        doc = json.loads(request)
        if (type(doc) is not dict or set(doc) != _FIELDS or frame(doc) != request
                or doc['schema'] != 'C11_POLICY_PROBE_V1'
                or not all(type(doc[k]) is str and _HASH.fullmatch(doc[k])
                           for k in ('challenge', 'receipt_sha256'))):
            raise ValueError
    except (UnicodeError, ValueError) as exc:
        raise ValueError('C11_HOST_POLICY_RELAY_PROBE_FORMAT') from exc
    status, signature = provider(doc['challenge'], doc['receipt_sha256'])
    if (type(status) is not bytes or not 1 <= len(status) <= 4096
            or type(signature) is not bytes or not 8 <= len(signature) <= 72):
        raise ValueError('C11_HOST_POLICY_RELAY_REPLY_SHAPE')
    reply = frame(dict(schema='C11_POLICY_REPLY_V1', status=status.hex(), signature=signature.hex()))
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
