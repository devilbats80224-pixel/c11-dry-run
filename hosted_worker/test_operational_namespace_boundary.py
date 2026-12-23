"""Isolated Docker Linux observation only; not admission or a pid-0 exception."""
from array import array
import fcntl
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
import fcntl,os,socket,struct,json,sys
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=['/opt/c11','/opt/c11/transport','/opt/c11_owned_modules','/opt/c11_worker']
from operational_writer_transfer import _receive, receive_verified_writer
from paper_runtime import PaperState, _exclusive_fdinfo
from operational_selected_grant import _bound_cgroup
receipt='a'*64
s=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
s.settimeout(4);s.connect('/c11-op-test/probe.sock')
peer=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
s.sendall(json.dumps(dict(peer=peer,pid=os.getpid(),pidns=os.readlink('/proc/self/ns/pid'))).encode())
selected_cid=s.recv(64).decode('ascii')
assert len(selected_cid)==64
actual_cgroup=Path('/proc/1/cgroup').read_text()
s.sendall(json.dumps(dict(exact_selected_cgroup_visible=_bound_cgroup(actual_cgroup,selected_cid),
                          hidden_root=(actual_cgroup.strip()=='0::/'))).encode())
try:
    received=receive_verified_writer(s,receipt)
except PermissionError:
    pass
else:
    os.close(received)
    raise AssertionError('C11_OPERATIONAL_NAMESPACE_UNAUTHENTICATED_FIXTURE_PEER')
fd=_receive(s,receipt)  # kernel observation; not receiver authorization
try:
    try:
        _exclusive_fdinfo(fd)
    except ValueError as why:
        assert str(why)=='C11_INHERITED_WRITER_NOT_EXCLUSIVE'
        with patch('paper_runtime.LOCK',Path('/c11-op-test/writer.lock')):
            try:
                PaperState._adopt_inherited_lock_for_proof(fd)
            except ValueError as refusal:
                assert str(refusal)=='C11_INHERITED_WRITER_NOT_EXCLUSIVE'
            else:
                raise AssertionError('C11_OPERATIONAL_INVISIBLE_LOCK_OWNER_ADMITTED')
        s.sendall(json.dumps(dict(policy_refused=True,ofd_visible=False,native_entered=False)).encode())
        assert s.recv(32)==b'fixture-complete'
    else:
        with patch('paper_runtime.LOCK',Path('/c11-op-test/writer.lock')),patch('paper_runtime.private_mount'):
            with PaperState._adopt_inherited_lock_for_proof(fd) as state:
                state.check_locked()
                os.close(fd);fd=-1
                s.sendall(json.dumps(dict(policy_refused=True,ofd_visible=True,native_entered=True)).encode())
                assert s.recv(32)==b'fixture-complete'
finally:
    if fd>=0:os.close(fd)
s.close()
"""


def docker(*args):
    return subprocess.check_output(('docker',*args),text=True,timeout=15,
                                   stderr=subprocess.STDOUT if args[0]=='logs' else None).strip()


def probe(image, scratch):
    if sys.platform!='linux' or not re.fullmatch(r'sha256:[a-f0-9]{64}',image):
        raise AssertionError('C11_OPERATIONAL_NAMESPACE_NOT_EXACT_LINUX_IMAGE')
    with tempfile.TemporaryDirectory(prefix='namespace-',dir=scratch) as tmp, \
         socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as listener:
        writer_path=Path(tmp)/'writer.lock'
        writer_path.touch(mode=0o600,exist_ok=False)
        listener.bind(f'{tmp}/probe.sock')
        socket_node=Path(tmp)/'probe.sock'
        socket_node.chmod(0o660)
        listener.listen(1)
        listener.settimeout(6)
        cid=docker('create','--pull','never','--network','none','--read-only','--cap-drop','ALL',
                   '--security-opt=no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}',
                   '--mount',f'type=bind,src={tmp},dst=/c11-op-test,readonly',
                   '--mount',f'type=bind,src={writer_path},dst=/c11-op-test/writer.lock',
                   '--entrypoint','python',image,'-I','-B','-c',CHILD)
        if re.fullmatch('[a-f0-9]{64}',cid) is None:
            raise AssertionError('C11_OPERATIONAL_NAMESPACE_UNBOUND_FIXTURE')
        try:
            docker('start',cid)
            try:
                child=listener.accept()[0]
            except TimeoutError as exc:
                # This is the exact isolated child, not service-wide logs.
                diagnostic=docker('logs','--tail','20',cid)
                raise AssertionError('C11_OPERATIONAL_NAMESPACE_EXPECTED_PID1_CONNECTION: '+diagnostic) from exc
            with child:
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
                child.sendall(cid.encode('ascii'))
                cgroup_observation=json.loads(child.recv(256))
                assert set(cgroup_observation)=={'exact_selected_cgroup_visible','hidden_root'}
                assert all(type(value) is bool for value in cgroup_observation.values())
                if before['HostConfig']['CgroupnsMode']=='private':
                    assert cgroup_observation==dict(exact_selected_cgroup_visible=False,hidden_root=True)
                with writer_path.open('r+b') as writer, writer_path.open('r+b') as competitor:
                    fcntl.flock(writer,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    packet=b'writer:'+b'a'*64
                    assert child.sendmsg([packet],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array('i',[writer.fileno()]))])==len(packet)
                    transfer=json.loads(child.recv(256))
                    assert transfer in (
                        dict(policy_refused=True,ofd_visible=False,native_entered=False),
                        dict(policy_refused=True,ofd_visible=True,native_entered=True))
                    if transfer['native_entered']:
                        writer.close()
                    try:
                        fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:
                        pass
                    else:
                        raise AssertionError('C11_OPERATIONAL_NAMESPACE_SECOND_WRITER_ADMITTED')
                    child.sendall(b'fixture-complete')
            assert docker('wait',cid)=='0'
            print('C11_OPERATIONAL_NAMESPACE_FIXTURE',json.dumps({
                'host_verified_exact_child_pid':True,'distinct_pid_namespace':True,
                'child_peer_pid_visible':report['peer'][0]!=0,
                'child_peer_uid_gid_visible':True,'authorized_to_start':False,**transfer,**cgroup_observation},sort_keys=True))
        finally:
            docker('rm','-f',cid)


if __name__=='__main__':
    probe(*sys.argv[1:])
