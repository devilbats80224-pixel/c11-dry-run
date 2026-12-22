import fcntl
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from runtime_support.paper.a1_same_epoch_transition import controlled_maintenance

E='e'*32
A='a'*64

@unittest.skipUnless(hasattr(os,'fork'),'native process lock fixture')
class Maintenance(unittest.TestCase):
    def test_actual_processes_same_account_success_rollback_and_refusal(self):
        for outcome in ('candidate','rollback','start-error','no-holder','unknown-holder','publication-error','unverified'):
            with self.subTest(outcome=outcome),tempfile.TemporaryDirectory() as t:
                p=Path(t);writer=p/'writer';writer.touch()
                reserve=p/'account-transition.lock';reserve.touch()
                ledger=p/'trades.c11.paper.sqlite'
                db=sqlite3.connect(ledger)
                try:db.executescript("CREATE TABLE trades(id,is_open);INSERT INTO trades VALUES(17,1)")
                finally:db.close()
                before=ledger.read_bytes()
                d=os.open(p,os.O_RDONLY|os.O_DIRECTORY);rs=reserve.stat()
                active={}
                def subject(v, image):
                    return dict(cid=v*64,image='sha256:'+image*64,approval_sha=str(int(v,16))*64,
                                epoch=E,account=A,strategy_sha=('e' if v=='2' else 'f')*64,
                                configuration_sha='7'*64,bootproof_sha=v*64)
                old,candidate,rollback=subject('1','a'),subject('2','b'),subject('3','c')
                def spawn(s):
                    self.assertFalse(active)
                    ack_read,ack_write=os.pipe();cmd_read,cmd_write=os.pipe()
                    pid=os.fork()
                    if pid==0:
                        try:
                            os.close(ack_read);os.close(cmd_write)
                            with writer.open('r+b') as lock:
                                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                                conn=sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True)
                                try:assert conn.execute('SELECT id,is_open FROM trades').fetchall()==[(17,1)]
                                finally:conn.close()
                                os.write(ack_write,b'1')
                                assert os.read(cmd_read,1)==b'1'
                            os._exit(0)
                        except BaseException:os._exit(9)
                    os.close(ack_write);os.close(cmd_read)
                    try: self.assertEqual(os.read(ack_read,1),b'1')
                    finally:os.close(ack_read)
                    active.update(s=s,pid=pid,stop=cmd_write)
                def stop(s):
                    self.assertEqual(active['s'],s)
                    os.write(active['stop'],b'1');os.close(active['stop'])
                    _,status=os.waitpid(active['pid'],0)
                    self.assertEqual(os.waitstatus_to_exitcode(status),0);active.clear()
                def observed():
                    if not active:
                        unknown=(outcome=='unknown-holder' and (p/f'{E}.1.candidate-intent.json').exists())
                        return dict(only= '9'*64 if unknown else None,account=A,writer=unknown)
                    with writer.open('r+b') as competing:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(competing,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    return dict(only=active['s']['cid'],account=A,writer=True)
                def publish(lease,s,proof):
                    self.assertEqual((os.fstat(lease).st_dev,os.fstat(lease).st_ino),(rs.st_dev,rs.st_ino))
                    with reserve.open('rb') as ordinary:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(ordinary,fcntl.LOCK_SH|fcntl.LOCK_NB)
                    self.assertFalse(active)
                    self.assertEqual(proof['restore_sha'],('d' if s==candidate else 'c')*64)
                    if outcome=='publication-error':raise OSError('synthetic uncertain write')
                    return s['cid']
                def start(s, proof):
                    self.assertEqual(s,candidate if not (p/f'{E}.1.rollback-intent.json').exists() else rollback)
                    with reserve.open('rb') as ordinary:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(ordinary,fcntl.LOCK_SH|fcntl.LOCK_NB)
                    self.assertFalse(proof['activation_authorized'])
                    self.assertEqual(ledger.read_bytes(),before)
                    if s==candidate and outcome=='start-error': raise OSError('synthetic launch transport failed')
                    if s==candidate and outcome in ('no-holder','unknown-holder'): return
                    spawn(s)
                def protect(s):
                    self.assertFalse(active)
                    return dict(account=A,restore_sha=('d' if s==old else 'c')*64,activation_authorized=False)
                spawn(old)
                args=dict(journal_fd=d,reservation_dir_fd=d,expected_reservation=(rs.st_dev,rs.st_ino),
                          epoch=E,attempt=1,account=A,old=old,candidate=candidate,rollback=rollback,
                          observe=observed,stop=stop,protect=protect,start=start,
                          verify_native=lambda s,_:s==rollback or outcome=='candidate',
                          verify_custody=lambda *_:outcome!='unverified',publish_selected=publish)
                try:
                    with self.assertRaises(PermissionError):
                        controlled_maintenance(**(args|dict(rollback=rollback|dict(strategy_sha='b'*64))))
                    self.assertEqual(active['s'],old)
                    if outcome=='unverified':
                        with self.assertRaises(PermissionError):controlled_maintenance(**args)
                        self.assertEqual(active['s'],old)
                        self.assertEqual(list(p.glob('*.json')),[])
                    elif outcome=='publication-error':
                        with self.assertRaises(OSError):controlled_maintenance(**args)
                        self.assertTrue((p/f'{E}.1.candidate-intent.json').exists())
                        self.assertFalse((p/f'{E}.1.rollback-intent.json').exists())
                    elif outcome=='unknown-holder':
                        with self.assertRaises(PermissionError):controlled_maintenance(**args)
                        self.assertFalse((p/f'{E}.1.rollback-intent.json').exists())
                    else:
                        expected='candidate' if outcome=='candidate' else 'rollback'
                        self.assertEqual(controlled_maintenance(**args),expected)
                        end=expected+'-native'
                        record=json.loads((p/f'{E}.1.{end}.json').read_text())
                        self.assertEqual(record['subject'],rollback if expected=='rollback' else candidate)
                        self.assertEqual(ledger.read_bytes(),before)
                        if expected=='rollback':
                            self.assertEqual(json.loads((p/f'{E}.1.rollback-verified-current.json').read_text())['subject']['restore_sha'],'c'*64)
                        stop(active['s']);spawn(old)
                        with self.assertRaises(PermissionError):controlled_maintenance(**(args|dict(attempt=2)))
                        self.assertEqual(active['s'],old)
                finally:
                    if active:stop(active['s'])
                    os.close(d)

if __name__=='__main__':unittest.main()
