"""One accepted Unix peer, one immutable operational receipt, one writer OFD.

No path, listener or process selection supplied by the child. The installed
supervisor must pin a root-created listener in its control mount, verify the
candidate CID together with its live PID/start/cgroup, and keep the master OFD
open through acknowledgment and subsequent native-ready validation.
"""
from array import array
import os
import re
import socket
import struct

DENIED='C11_OPERATIONAL_WRITER_TRANSFER_REFUSED'
SIZE=array('i').itemsize


def _frame(prefix, digest):
    if type(digest) is not str or re.fullmatch('[a-f0-9]{64}',digest) is None:
        raise ValueError(DENIED)
    return prefix+digest.encode('ascii')


def _send(sock,digest,fd):
    msg=_frame(b'writer:',digest)
    if sock.sendmsg([msg],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array('i',[fd]))])!=len(msg):
        raise OSError(DENIED)


def _receive(sock,digest):
    expected=_frame(b'writer:',digest)
    msg,anc,flags,_=sock.recvmsg(len(expected)+1,socket.CMSG_SPACE(2*SIZE),
                               getattr(socket,'MSG_CMSG_CLOEXEC',0))
    fds=[]
    invalid=False
    try:
        for level,kind,data in anc:
            if level!=socket.SOL_SOCKET or kind!=socket.SCM_RIGHTS:
                invalid=True
                continue
            values=array('i')
            values.frombytes(data[:len(data)//SIZE*SIZE])
            fds.extend(values)
            invalid|=len(data)%SIZE!=0
        if (msg!=expected or len(anc)!=1 or len(fds)!=1 or invalid
                or flags&(socket.MSG_TRUNC|socket.MSG_CTRUNC)):
            raise PermissionError(DENIED)
        os.set_inheritable(fds[0],False)
        return fds.pop()
    finally:
        for fd in fds: os.close(fd)


def _ack(sock,digest):
    sock.sendall(_frame(b'locked:',digest))


def _read_ack(sock,digest):
    expected=_frame(b'locked:',digest)
    if sock.recv(len(expected)+1)!=expected:
        raise PermissionError(DENIED)


def _linux_peer(sock):
    if (sock.family!=socket.AF_UNIX or sock.type!=socket.SOCK_SEQPACKET
            or not hasattr(socket,'SO_PEERCRED')):
        raise PermissionError(DENIED)
    p,u,g=struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    if p<=0 or min(u,g)<0:
        raise PermissionError(DENIED)
    return p,u,g


def send_verified_writer(sock,digest,fd,*,expected_host_pid,verify_retired_successor):
    """Host only; retain fd on every outcome. Callback must verify live identity."""
    peer=_linux_peer(sock)
    if peer!=(expected_host_pid,1000,2000) or verify_retired_successor(peer[0]) is not True:
        raise PermissionError(DENIED)
    from paper_runtime import _exclusive_fdinfo
    _exclusive_fdinfo(fd)
    _send(sock,digest,fd)
    _read_ack(sock,digest)
    if verify_retired_successor(peer[0]) is not True:
        raise PermissionError(DENIED)


def receive_verified_writer(sock,digest,*,expected_root_pid=None):
    """Native control pin must establish root listener custody before connecting."""
    pid,uid,gid=_linux_peer(sock)
    if (uid,gid)!=(0,0) or (expected_root_pid is not None and pid!=expected_root_pid):
        raise PermissionError(DENIED)
    from paper_runtime import _exclusive_fdinfo
    fd=_receive(sock,digest)
    try:
        _exclusive_fdinfo(fd)
        return fd
    except BaseException:
        os.close(fd)
        raise
