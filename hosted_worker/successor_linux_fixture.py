"""Packaged root-only successor proof: real UID, FDs, sockets and SQLite identity."""
from contextlib import ExitStack, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from runtime_support.paper.a1_supervisor_permit import create_epoch_permit
from runtime_support.paper.a1_supervisor_runtime import classifier_probe_argv
from runtime_support.paper.a1_supervisor_successor import (CONTROL, ENTRY, FAILURE, canonical,
    check_retired_sandbox, preserve_predecessor)
from supervisor_epoch import MARKER, marker_name, marker_record, verify_permit


class SuccessorLinux(unittest.TestCase):
    def test_root_isolated_populated_predecessor_control_to_new_control(self):
        self.assertEqual(os.geteuid(),0)
        with TemporaryDirectory() as temporary, ExitStack() as stack:
            root=Path(temporary)
            def directory(name,uid,gid,mode):
                path=root/name
                path.mkdir()
                path.chmod(mode)
                os.chown(path,uid,gid)
                fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                stack.callback(os.close,fd)
                return path,fd
            state,statefd=directory("state",1000,2000,0o700)
            old,oldfd=directory("old-control",0,2000,0o750)
            new,newfd=directory("new-control",0,2000,0o750)
            pub,_=directory("published",501,2000,0o750)
            def put(path,raw,uid,gid,mode):
                with path.open("xb") as stream: stream.write(raw)
                os.chown(path,uid,gid);path.chmod(mode)
            def listener(path):
                sock=stack.enter_context(socket.socket(socket.AF_UNIX,socket.SOCK_STREAM))
                sock.bind(str(path));os.chown(path,0,2000);path.chmod(0o660);sock.listen()
                return sock
            listeners=[listener(p/"public-market.sock") for p in (old,new)]
            writer=state/"c11-paper.writer.lock"
            put(writer,b"",1000,2000,0o600)
            writerfd=os.open(writer,os.O_RDONLY|os.O_NOFOLLOW)
            stack.callback(os.close,writerfd)
            import fcntl
            fcntl.flock(writerfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            for name,tables in (
                ("trades.c11.paper.sqlite",("trades","orders")),
                ("observer-native-owned-v1.sqlite",("source_bucket","native_position_sample")),
                ("docker-observer.sqlite",("source_bucket","openmarket")),
                ("causal-candles.sqlite",("candle",)),
            ):
                path=state/name
                with closing(sqlite3.connect(path)) as db,db:
                    for table in tables:db.execute(f'CREATE TABLE "{table}" (fixture)')
                    if "source_bucket" in tables:db.execute("INSERT INTO source_bucket VALUES (1)")
                path.chmod(0o600);os.chown(path,1000,2000)
            from stage_pin import RUNTIME_SHA,CATALOG_SHA
            node=pub.stat()
            profile=dict(schema="C11_SUPERVISOR_INSTALL_V1",installation_id="a"*64,
                         manifest=RUNTIME_SHA,catalog=CATALOG_SHA,public_mount=[node.st_dev,node.st_ino,node.st_dev,node.st_ino],
                         paper_only=True)
            raw=canonical(profile);pin=sha256(raw).hexdigest()
            put(new/"prior-installed-profile.json",raw,0,2000,0o440)
            now=time.time_ns()//1_000_000
            with patch("runtime_support.paper.a1_supervisor_permit.time.time_ns",return_value=(now-62_000)*1_000_000):
                previous=create_epoch_permit(authority_fd=oldfd,fresh_state_fd=statefd,installed_profile=profile,
                                              installed_pin=pin,generation_floor=5)
            oldraw=(old/"epoch.json").read_bytes()
            p=verify_permit(profile,raw,pin,json.loads(oldraw),oldraw,
                            manifest=RUNTIME_SHA,catalog=CATALOG_SHA,now=now-61_000)
            self.assertEqual(p.grant_sha,previous)
            created=canonical(marker_record(p,now-61_000,100))
            put(state/MARKER,created,1000,2000,0o600)
            put(state/"c11-native-owned-startup-status.json",
                canonical(dict(phase="REFUSED",code="OTHER_STARTUP_ERROR",wall_ms=now-60_000)),1000,2000,0o600)
            def m(name,dst,host,write):return dict(Name=name,Destination=dst,Source=str(host),RW=write,Type="volume")
            common=[m("private-state","/c11-paper",state,True),m("private-public","/oi20-docker-publication",pub,False)]
            configs=dict(Entrypoint=ENTRY,User="1000:2000",Env=["HOME=/home/ftuser"],
                         Labels={"com.c11.paper-supervisor.install-sha256":pin})
            prior=dict(Id="b"*64,State=dict(Status="exited",Running=False,ExitCode=2,Pid=0,FinishedAt="2026-01-01Z"),
                       Config=configs,HostConfig={},Mounts=common+[m("control-old",CONTROL,old,False)])
            target=dict(Id="c"*64,State=dict(Status="created",Running=False),Config=configs,
                        HostConfig={},Mounts=common+[m("control-new",CONTROL,new,False)])
            trace=b"\n".join(json.dumps(dict(schema="c11-reviewed-startup-info-v1",state=s),separators=(",",":")).encode()
                for s in ("VERIFIED_FRESH_REVIEW_ENTERING_EXCLUSIVE_STATE",FAILURE,"PAPER_STARTUP_REFUSED_OR_STOPPED"))
            args=dict(authority_fd=newfd,predecessor_authority_fd=oldfd,state_fd=statefd,
                      writer_fd=writerfd,profile=profile,previous=prior,candidate=target,logs=trace)
            eligible=check_retired_sandbox(**args,archived=False)
            self.assertEqual(eligible.prior_grant,previous)
            self.assertFalse((new/"epoch.json").exists())
            # Real new Unix listener before issuing a permit. Native public
            # classifier uses only local synthetic bytes and never HTTP.
            import paper_public_relay as relay
            import public_market
            client=stack.enter_context(socket.socket(socket.AF_UNIX,socket.SOCK_STREAM))
            client.connect(str(new/"public-market.sock"))
            connected,_=listeners[1].accept()
            with connected:
                import threading
                good=b'{"symbols":[{"symbol":"BTCUSDT","underlyingSubType":["CRYPTO"],"underlyingType":"COIN","contractType":"PERPETUAL","baseAsset":"BTC","status":"TRADING","quoteAsset":"USDT","marginAsset":"USDT"}]}'
                def upstream(req):
                    self.assertEqual((req.origin,req.target),("futures",public_market.PATH))
                    return relay.Reply(200,(("Content-Type","application/json"),),good)
                worker=threading.Thread(target=relay.serve_one,args=(connected,0,0,upstream))
                worker.start()
                try:
                    classified=public_market.fetch_via_relay(lambda o,t:relay.exchange(client,o,t))
                finally:
                    worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertEqual(classified.verified,{"BTCUSDT":"BTC/USDT:USDT"})
            self.assertIn("--network",classifier_probe_argv("sha256:"+"e"*64,"control-new"))
            old_inode=(old/"epoch.json").stat().st_ino; marker_inode=(state/MARKER).stat().st_ino
            preserve_predecessor(authority_fd=newfd,predecessor_authority_fd=oldfd,state_fd=statefd,checked=eligible)
            self.assertEqual(check_retired_sandbox(**args),eligible)
            current=create_epoch_permit(authority_fd=newfd,fresh_state_fd=statefd,installed_profile=profile,
                     installed_pin=pin,generation_floor=6,authenticated_successor=eligible)
            newraw=(new/"epoch.json").read_bytes()
            q=verify_permit(profile,raw,pin,json.loads(newraw),newraw,
                            manifest=RUNTIME_SHA,catalog=CATALOG_SHA,now=time.time_ns()//1_000_000)
            self.assertEqual(q.grant_sha,current)
            self.assertEqual((q.ledger,q.archive,q.writer),(p.ledger,p.archive,p.writer))
            self.assertNotEqual(p.epoch,q.epoch)
            self.assertNotEqual(marker_name(q),MARKER)
            self.assertEqual((old/"epoch.json").read_bytes(),oldraw)
            self.assertEqual((old/"epoch.json").stat().st_ino,old_inode)
            self.assertEqual((state/MARKER).read_bytes(),created)
            self.assertEqual((state/MARKER).stat().st_ino,marker_inode)
            for invalid in (args|{"candidate":target|{"Mounts":prior["Mounts"]}},
                            args|{"logs":trace+b'\n{"schema":"c11-reviewed-startup-info-v1","state":"NATIVE_RUN_ENTERED"}'}):
                with self.assertRaises(ValueError):
                    check_retired_sandbox(**invalid)
