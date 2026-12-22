import fcntl
import os
from types import SimpleNamespace as N
from pathlib import Path
import tempfile
import unittest
from runtime_support.paper.a1_supervisor_runtime import _operational_fence, _unique_writer_pid, _operational_peer


class OperationalFence(unittest.TestCase):
    def test_fence_holds_reservation_until_native_acquires(self):
        with tempfile.TemporaryDirectory() as tmp:
            writer=Path(tmp)/'writer'
            reservation=Path(tmp)/'reservation'
            writer.touch(mode=0o600)
            reservation.touch(mode=0o600)
            facts=writer.stat()
            sequence=[]
            with reservation.open('r+b') as r, writer.open('r+b') as w, writer.open('r+b') as child:
                def under_fence():
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(child,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    sequence.append('checked_and_consumed')
                    return True
                def readback():
                    with reservation.open('r+b') as competitor:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(competitor,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    fcntl.flock(child,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    sequence.append('native_canonical_writer_acquired')
                    return os.getpid()
                _operational_fence(r.fileno(),w.fileno(),(facts.st_dev,facts.st_ino),
                                   owner=os.getuid(),verify_and_consume=under_fence,
                                   begin_and_readback=readback, read_writer_owner=lambda _i,pid:pid)
                self.assertEqual(sequence,['checked_and_consumed','native_canonical_writer_acquired'])
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(w,fcntl.LOCK_EX|fcntl.LOCK_NB)
    def test_busy_or_replaced_fails_before_any_callback(self):
        with tempfile.TemporaryDirectory() as tmp:
            writer=Path(tmp)/'w'
            reservation=Path(tmp)/'r'
            writer.touch(mode=0o600)
            reservation.touch(mode=0o600)
            facts=writer.stat()
            with reservation.open('r+b') as r,writer.open('r+b') as w,writer.open('r+b') as other:
                fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
                for identity in ((facts.st_dev,facts.st_ino), (facts.st_dev,facts.st_ino+1)):
                    with self.assertRaises((BlockingIOError,ValueError)):
                        _operational_fence(r.fileno(),w.fileno(),identity,owner=os.getuid(),
                            verify_and_consume=lambda:self.fail('unexpected claim'),
                            begin_and_readback=lambda:self.fail('unexpected launch'),
                            read_writer_owner=lambda *_:self.fail('unexpected readback'))

    def test_linux_lock_witness_exact_owner_no_waiters(self):
        expected=N(st_dev=os.makedev(8,1),st_ino=583)
        line="37: FLOCK ADVISORY WRITE 412 08:01:583 0 EOF"
        self.assertEqual(_unique_writer_pid(line,expected,412),412)
        for bad,pid in ((line,413),(line+"\n"+line,412),(line+"\n38: -> FLOCK ADVISORY WRITE 413 08:01:583 0 EOF",412),
                        (line.replace("08:01:583","08:01:584"),412),(line.replace("FLOCK","POSIX"),412)):
            with self.assertRaises(ValueError): _unique_writer_pid(bad,expected,pid)

    def test_host_peer_rechecks_pinned_identity(self):
        cid='a'*64
        row=dict(cid=cid,image='sha256:'+'b'*64,host_pid=789,start_ticks=312,
                 cgroup='/system.slice/docker-'+cid+'.scope',mount=(1,2),ledger=(3,4),writer=(3,5),pidfd_alive=True)
        args={('expected_'+k):row[k] for k in
              ('cid','image','host_pid','start_ticks','mount','ledger','writer')}
        args['expected_pid']=args.pop('expected_host_pid')
        self.assertEqual(_operational_peer(row,dict(row),**args),789)
        for change in (dict(start_ticks=313),dict(pidfd_alive=False),dict(cgroup='/docker/'+cid+'x'),
                       dict(writer=(3,6)),dict(ledger=(3,6)),dict(mount=(1,3)),dict(host_pid=790)):
            with self.subTest(change=change),self.assertRaises(ValueError):
                _operational_peer(row,row|change,**args)
        with self.assertRaises(ValueError):
            wrong=row|dict(cgroup='/docker/'+cid+'x')
            _operational_peer(wrong,wrong,**args)

if __name__=='__main__': unittest.main()
