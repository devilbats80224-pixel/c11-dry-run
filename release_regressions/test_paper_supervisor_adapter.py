from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest import TestCase, skipUnless

from runtime_support.paper.supervisor_adapter import ApprovedRuntime, start_owned_epoch

FIXTURE = b"public-fixture-only"
PIN = hashlib.sha256(FIXTURE).hexdigest()
IMAGE = "sha256:"+"a"*64
SCRIPT = f"#!{sys.executable}\n".encode() + b'''import fcntl,hashlib,os,sqlite3,sys
_,v,epoch,image,wallet,d,lock,source,expected,generation=sys.argv
assert generation=="2" and v=="paper-fresh-v1" and wallet=="1000" and image.startswith("sha256:")
assert set(os.environ) <= {"LANG","PATH","LC_CTYPE"} and "PATH" in os.environ
fd=int(d)
assert os.fstat(fd).st_mode & 0o777 == 0o700
assert os.fstat(int(lock)).st_ino==os.stat("writer.lock",dir_fd=fd).st_ino
independent=os.open("writer.lock",os.O_RDONLY,dir_fd=fd)
try:
    try:
        fcntl.flock(independent,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        pass
    else:
        raise AssertionError("write lease not held")
finally:
    os.close(independent)
assert hashlib.sha256(os.pread(int(source),4096,0)).hexdigest()==expected
with sqlite3.connect(f"/proc/self/fd/{fd}/trades.paper.sqlite") as db:
    db.execute("CREATE TABLE trace(id TEXT, wallet INTEGER)")
    db.execute("INSERT INTO trace VALUES (?,?)",(epoch,int(wallet)))
'''


@skipUnless(sys.platform=="linux","Linux descriptor handoff")
class SupervisorAdapter(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.runner=self.root/"approved"
        self.source=self.root/"snapshot"
        self.runner.write_bytes(SCRIPT)
        self.runner.chmod(0o500)
        self.source.write_bytes(FIXTURE)
        self.source.chmod(0o400)
        self.install=ApprovedRuntime(self.root,IMAGE,hashlib.sha256(SCRIPT).hexdigest())

    def run_epoch(self,name,*,image=IMAGE,source_hash=PIN):
        with ExitStack() as stack:
            runner=stack.enter_context(self.runner.open("rb"))
            source=stack.enter_context(self.source.open("rb"))
            return start_owned_epoch(self.install,name,runner_fd=runner.fileno(),
                                     public_snapshot_fd=source.fileno(),observed_image=image,
                                     approved_public_sha256=source_hash,
                                     approved_public_check=lambda raw: 2 if raw is FIXTURE or raw==FIXTURE else 0)

    def test_same_supervisor_executes_two_fresh_ledger_namespaces(self):
        for name in ("one","two"):
            self.run_epoch(name)
            with sqlite3.connect(self.root/name/"trades.paper.sqlite") as db:
                self.assertEqual(db.execute("SELECT * FROM trace").fetchall(),[(name,1000)])
        self.assertNotEqual((self.root/"one"/"trades.paper.sqlite").stat().st_ino,
                            (self.root/"two"/"trades.paper.sqlite").stat().st_ino)
        with self.assertRaises(FileExistsError):
            self.run_epoch("one")

    def test_wrong_image_source_or_runner_refused_before_allocation(self):
        with self.assertRaisesRegex(ValueError,"IMAGE_MISMATCH"):
            self.run_epoch("wrong",image="sha256:"+"b"*64)
        with self.assertRaisesRegex(ValueError,"SNAPSHOT_MISMATCH"):
            self.run_epoch("wrong",source_hash="c"*64)
        self.runner.chmod(0o700)
        with self.assertRaisesRegex(ValueError,"RESOURCE_NOT_READONLY"):
            self.run_epoch("wrong")
        self.runner.write_bytes(SCRIPT+b"\n")
        self.runner.chmod(0o500)
        with self.assertRaisesRegex(ValueError,"RUNNER_MISMATCH"):
            self.run_epoch("wrong")
        self.assertFalse((self.root/"wrong").exists())


class A1PublicObservation(TestCase):
    def test_only_exact_live_readonly_route_and_unexpired_public_frame(self):
        from datetime import datetime, timezone
        import json
        from runtime_support.paper import oi20_publication_gate as gate
        now=datetime(2026,12,17,12,0,30,tzinfo=timezone.utc)
        frame={"schema":gate.SCHEMA,"source":gate.SOURCE,"origin":gate.ORIGIN,
               "request_sha256":gate.QUERY,"source_as_of":None,"entry_authorized":False,
               "orders_enabled":False,"observation_only":True,"generation":2,
               "provider_ingestion":{"status":"FRESH_OBSERVATION","terminal":False,
                   "received_at":"2026-12-17T12:00:00.000Z",
                   "lease_until":"2026-12-17T12:01:00.000Z","numeric_rows":60}}
        route={"publisher_image":gate.PUBLISHER_IMAGE,"volume_name":gate.VOLUME,
               "relative_path":gate.PATH}
        def read(payload,**kw):
            return gate.fresh_a1_header(json.dumps(payload).encode(),now=kw.pop("now",now),
                                       **(route | kw))
        self.assertEqual(read(frame),2)
        with self.assertRaisesRegex(ValueError,"ROUTE_MISMATCH"):
            read(frame,volume_name="other")
        with self.assertRaisesRegex(ValueError,"OBSERVATION_REFUSED"):
            read(frame,now=now.replace(minute=1))
        with self.assertRaisesRegex(ValueError,"OBSERVATION_REFUSED"):
            read(frame | {"orders_enabled":True})
        mounts=[
            {"Destination":"/oi20-docker-publication","Type":"volume","Name":gate.VOLUME,"RW":False},
            {"Destination":"/c11-paper","Type":"volume","Name":"epoch-one","RW":True},
        ]
        gate.verify_mount_pair(mounts,fresh_epoch_volume="epoch-one")
        with self.assertRaisesRegex(ValueError,"MOUNTS_REFUSED"):
            gate.verify_mount_pair([mounts[0] | {"RW":True},mounts[1]],fresh_epoch_volume="epoch-one")
        with self.assertRaisesRegex(ValueError,"MOUNTS_REFUSED"):
            gate.verify_mount_pair(mounts,fresh_epoch_volume="epoch-two")

    def test_exact_stopped_oci_namespace_matches_held_fresh_state_and_two_mounts(self):
        from copy import deepcopy
        import json
        from runtime_support.paper.a1_oci_scope import ENTRY,verify_created_scope
        from runtime_support.paper.oi20_publication_gate import VOLUME
        from runtime_support.paper.paper_epoch_admission import Binding,allocate_new
        binding=Binding("a"*64,"b"*64)
        with tempfile.TemporaryDirectory() as base:
            with allocate_new(Path(base),"fresh",installed=binding,observed=binding) as epoch:
                expected_env=["LANG=C","PATH=/usr/bin:/bin"]
                env_pin=hashlib.sha256(json.dumps(expected_env,separators=(",",":")).encode()).hexdigest()
                config={"Image":IMAGE,"Path":ENTRY[0],"Args":ENTRY[1:],
                        "State":{"Status":"created","Running":False},
                        "Config":{"Env":expected_env,"Entrypoint":ENTRY,"Cmd":None,
                                  "User":"1000:2000","Tty":False},
                        "HostConfig":{"NetworkMode":"public-c11","ReadonlyRootfs":True,
                                      "Privileged":False,"CapDrop":["ALL"],"SecurityOpt":["no-new-privileges"],
                                      "RestartPolicy":{"Name":"no"},"IpcMode":"private"},
                        "Mounts":[{"Destination":"/c11-paper","Name":"test-paper-fresh","Type":"volume",
                                   "Source":str(epoch.directory),"RW":True},
                                  {"Destination":"/oi20-docker-publication","Name":VOLUME,"Type":"volume","RW":False}]}
                def verify(candidate):
                    return verify_created_scope(candidate,installed_image=IMAGE,
                         fresh_volume="test-paper-fresh",public_network="public-c11",
                         installed_environment_sha256=env_pin,
                         directory_fd=epoch.directory_fd,writer_fd=epoch.writer_fd)
                self.assertEqual(verify(config),IMAGE)
                for area,key,foreign in (("State","Running",True),("Config","Env",["BINANCE_KEY=synthetic"]),
                                         ("HostConfig","Privileged",True),("Mounts",0,None)):
                    candidate=deepcopy(config)
                    if area=="Mounts":
                        candidate[area][key]["Source"]=base
                    else:
                        candidate[area][key]=foreign
                    with self.assertRaisesRegex(ValueError,"OCI_PROFILE_REFUSED"):
                        verify(candidate)

    def test_root_supervisor_accepts_only_worker_owned_native_state_and_lock(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from runtime_support.paper.a1_oci_scope import _state_owners_match
        worker=SimpleNamespace(st_uid=1000,st_gid=2000)
        root=SimpleNamespace(st_uid=0,st_gid=0)
        with patch("runtime_support.paper.a1_oci_scope.os.geteuid",return_value=0), patch(
                "runtime_support.paper.a1_oci_scope.os.getegid",return_value=0):
            self.assertTrue(_state_owners_match(worker,worker,True))
            self.assertFalse(_state_owners_match(root,worker,True))
            self.assertFalse(_state_owners_match(worker,root,True))
            self.assertTrue(_state_owners_match(root,root,False))
            self.assertFalse(_state_owners_match(worker,worker,False))
