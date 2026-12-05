"""Bounded local transport for policy rechecks. The verifier, not this channel, grants trust."""
import os
import re
import select
import stat
from threading import get_ident
from time import monotonic

from binding import Hold, canonical, load

_DIGEST=re.compile(r'[a-f0-9]{64}')
_HEX=re.compile(r'(?:[a-f0-9]{2})+')
_MAX_FRAME=8448
_REFUSED='C11_STANDING_WIRE_FAILED'


class PolicyWire:
    def __init__(self, reply_fd, request_fd, *, timeout_s=2):
        if (type(reply_fd) is not int or type(request_fd) is not int or reply_fd==request_fd
                or type(timeout_s) not in (int,float) or not 0<timeout_s<=5):
            raise Hold(_REFUSED)
        for fd in (reply_fd,request_fd):
            if not stat.S_ISFIFO(os.fstat(fd).st_mode):
                raise Hold(_REFUSED)
        self._in,self._out,self._timeout=reply_fd,request_fd,timeout_s
        self._thread=get_ident()
        self._closed=False

    def __call__(self, challenge, digest):
        if self._closed or get_ident()!=self._thread or not all(
                type(v) is str and _DIGEST.fullmatch(v) for v in (challenge,digest)):
            raise Hold(_REFUSED)
        deadline=monotonic()+self._timeout
        try:
            request=canonical(dict(schema='C11_POLICY_PROBE_V1',challenge=challenge,receipt_sha256=digest))+b'\n'
            if not select.select([], [self._out], [], max(0.,deadline-monotonic()))[1]:
                raise Hold(_REFUSED)
            if os.write(self._out,request)!=len(request):
                raise Hold(_REFUSED)
            reply=bytearray()
            while len(reply)<_MAX_FRAME:
                remaining=deadline-monotonic()
                if remaining<=0 or not select.select([self._in], [], [], remaining)[0]:
                    raise Hold(_REFUSED)
                chunk=os.read(self._in,min(_MAX_FRAME-len(reply),1024))
                if not chunk:
                    raise Hold(_REFUSED)
                reply.extend(chunk)
                if b'\n' in chunk:
                    break
            if not reply.endswith(b'\n') or reply.count(b'\n')!=1:
                raise Hold(_REFUSED)
            wire=bytes(reply[:-1])
            record=load(wire,_MAX_FRAME)
            if (wire!=canonical(record) or set(record)!={'schema','status','signature'}
                    or record['schema']!='C11_POLICY_REPLY_V1'):
                raise Hold(_REFUSED)
            status,signature=record['status'],record['signature']
            if (type(status) is not str or not 2<=len(status)<=8192 or not _HEX.fullmatch(status)
                    or type(signature) is not str or not 16<=len(signature)<=144 or not _HEX.fullmatch(signature)):
                raise Hold(_REFUSED)
            return bytes.fromhex(status),bytes.fromhex(signature)
        except (OSError,ValueError) as exc:
            self._closed=True  # A broken frame can never be resumed on this stream.
            raise Hold(_REFUSED) from exc
