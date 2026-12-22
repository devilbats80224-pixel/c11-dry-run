from array import array
import fcntl
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch
from operational_writer_transfer import _send, _receive, _ack, _read_ack, _linux_peer
from paper_runtime import PaperState

R='a'*64

@unittest.skipUnless(hasattr(os,'fork'),'requires separate native processes')
class Transfer(unittest.TestCase):
    def test_actual_scm_transfer_no_gap_with_native_writer(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'writer';p.touch(mode=0o600)
            l,r=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET if sys.platform=="linux" else socket.SOCK_STREAM)
            l.settimeout(3);r.settimeout(3)
            fd=os.open(p,os.O_RDWR)
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            pid=os.fork()
            if pid==0:
                try:
                    l.close();os.close(fd)  # lock may only arrive through SCM
                    incoming=_receive(r,R)
                    with patch('paper_runtime.LOCK',p),patch('paper_runtime.private_mount'),patch('paper_runtime._exclusive_fdinfo') if sys.platform!='linux' else __import__('contextlib').nullcontext():
                        armed=PaperState._adopt_inherited_lock_for_proof(incoming)
                        os.close(incoming)
                        with armed:
                            armed.check_locked()
                            _ack(r,R)
                            assert r.recv(8)==b'release'
                    os._exit(0)
                except BaseException: os._exit(9)
            try:
                r.close();_send(l,R,fd);_read_ack(l,R)
                os.close(fd);fd=-1   # only exact native successor now holds OFD
                with patch('paper_runtime.LOCK',p),patch('paper_runtime.private_mount'),patch('paper_runtime._exclusive_fdinfo') if sys.platform!='linux' else __import__('contextlib').nullcontext():
                    with self.assertRaises(BlockingIOError):
                        with PaperState(require_existing=True): self.fail('second writer entered')
                    l.sendall(b'release')
                    _,status=os.waitpid(pid,0);pid=-1
                    self.assertEqual(os.waitstatus_to_exitcode(status),0)
                    with PaperState(require_existing=True) as state: state.check_locked()
            finally:
                l.close()
                if fd>=0:os.close(fd)
                if pid>0:os.waitpid(pid,0)

    def test_wrong_receipt_extra_or_missing_fd_refuses(self):
        with tempfile.TemporaryFile() as temp:
            for message,num in ((b'writer:'+b'z'*64,1),(b'writer:'+R.encode(),2),(b'writer:'+R.encode(),0)):
                with self.subTest(num=num):
                    l,r=socket.socketpair()
                    try:
                        anc=[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array('i',[temp.fileno()]*num))] if num else []
                        l.sendmsg([message],anc)
                        with self.assertRaises(PermissionError): _receive(r,R)
                    finally:l.close();r.close()

    @unittest.skipUnless(sys.platform=='linux','Linux kernel peer credentials')
    def test_linux_connected_peer_pid_is_accepted_process(self):
        with tempfile.TemporaryDirectory() as t:
            listener=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
            target=str(Path(t)/'writer.sock')
            listener.bind(target);listener.listen(1);listener.settimeout(3)
            pid=os.fork()
            if pid==0:
                try:
                    listener.close()
                    with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as child:
                        child.connect(target)
                        assert child.recv(8)==b'accepted'
                    os._exit(0)
                except BaseException: os._exit(9)
            try:
                with listener.accept()[0] as peer:
                    self.assertEqual(_linux_peer(peer),(pid,os.getuid(),os.getgid()))
                    peer.sendall(b'accepted')
            finally:
                listener.close()
                _,status=os.waitpid(pid,0)
            self.assertEqual(os.waitstatus_to_exitcode(status),0)

if __name__=='__main__': unittest.main()
