"""Isolated Docker Linux observation only; not admission or a pid-0 exception."""
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile

# The child has a different PID namespace, NO host /proc bind and no privilege.
CHILD = r"""
import os,socket,struct,json
s=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
s.settimeout(4);s.connect('/c11-op-test/probe.sock')
peer=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
s.sendall(json.dumps(dict(peer=peer,pid=os.getpid(),pidns=os.readlink('/proc/self/ns/pid'))).encode())
assert s.recv(32)==b'fixture-complete'
s.close()
"""


def docker(*args):
    return subprocess.check_output(('docker',*args), text=True, timeout=15).strip()


def probe(image, scratch):
    if sys.platform!='linux' or not re.fullmatch(r'sha256:[a-f0-9]{64}',image):
        raise AssertionError('C11_OPERATIONAL_NAMESPACE_NOT_EXACT_LINUX_IMAGE')
    with tempfile.TemporaryDirectory(prefix='namespace-',dir=scratch) as tmp, \
         socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as listener:
        listener.bind(f'{tmp}/probe.sock')
        socket_node=Path(tmp)/'probe.sock'
        socket_node.chmod(0o660)
        listener.listen(1)
        listener.settimeout(6)
        cid=docker('create','--pull','never','--network','none','--read-only','--cap-drop','ALL',
                   '--security-opt=no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}',
                   '--mount',f'type=bind,src={tmp},dst=/c11-op-test,readonly',
                   '--entrypoint','python',image,'-I','-B','-c',CHILD)
        if re.fullmatch('[a-f0-9]{64}',cid) is None:
            raise AssertionError('C11_OPERATIONAL_NAMESPACE_UNBOUND_FIXTURE')
        try:
            docker('start',cid)
            with listener.accept()[0] as child:
                child.settimeout(4)
                sender,uid,gid=struct.unpack('3i',child.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                assert uid==os.getuid() and gid==os.getgid() and sender>1
                before=json.loads(docker('inspect',cid))[0]
                assert (before['Id'],before['Image'],before['State']['Pid'],before['State']['Running'])==(
                    cid,image,sender,True)
                assert before['HostConfig']['NetworkMode']=='none' and before['HostConfig']['PidMode'] in ('','private')
                report=json.loads(child.recv(256))
                assert set(report)=={'peer','pid','pidns'} and report['pidns']!=os.readlink('/proc/self/ns/pid')
                assert report['peer'][1:]==[os.getuid(),os.getgid()]
                assert report['peer'][0] in (0,os.getpid())
                assert report['pid']==1
                child.sendall(b'fixture-complete')
            assert docker('wait',cid)=='0'
            print('C11_OPERATIONAL_NAMESPACE_FIXTURE',json.dumps({
                'host_verified_exact_child_pid':True,'distinct_pid_namespace':True,
                'child_peer_pid_visible':report['peer'][0]!=0,
                'child_peer_uid_gid_visible':True,'authorized_to_start':False},sort_keys=True))
        finally:
            docker('rm','-f',cid)


if __name__=='__main__':
    probe(*sys.argv[1:])
