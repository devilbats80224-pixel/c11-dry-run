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

    def test_constructor_lineage_matches_both_immutable_markers(self):
        from hashlib import sha256
        from runtime_support.paper.a1_supervisor_successor import canonical, verify_constructor_marker_chain
        def pair(epoch, interval, ticks, ancestor=None):
            grant={"schema":"C11_SUPERVISOR_PURE_EPOCH_V1","epoch":epoch*64,
                   "install_sha":"a"*64,"issued_ms":interval,"expires_ms":interval+60}
            if ancestor: grant["successor"]=ancestor
            raw=canonical(grant)
            return raw,canonical({"schema":"C11_SUPERVISOR_FRESH_CONSUMED_V1","epoch":epoch*64,
                                 "install":"a"*64,"permit":sha256(raw).hexdigest(),
                                 "at_ms":interval+1,"process_start_ticks":ticks})
        first=pair("b",100,20)
        proof={"grant":sha256(first[0]).hexdigest(),"marker":sha256(first[1]).hexdigest(),
               "container":"d"*64,"status":"e"*64}
        second=pair("c",200,40,proof)
        verify_constructor_marker_chain(*first,*second,status_wall_ms=250,now_ms=300)
        for chain in ((*second,*first),(*first,second[0],first[1]),(*first,*pair("c",200,20,proof)),
                      (*first,*pair("c",200,40,proof|{"marker":"f"*64}))):
            with self.assertRaisesRegex(ValueError,"PAPER_SUPERVISOR_SUCCESSOR_REFUSED"):
                verify_constructor_marker_chain(*chain,status_wall_ms=250,now_ms=300)

    def test_constructor_existing_archive_requires_complete_immutable_shape_before_readback(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from runtime_support.paper.a1_supervisor_runtime import _archived_constructor_control
        with TemporaryDirectory() as temp:
            root=Path(temp)
            fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:
                for name in ("prior-installed-profile.json","public-market.sock"):
                    (root/name).touch()
                self.assertIs(_archived_constructor_control(fd,True),False)
                (root/"original-consumed-grant.json").touch()
                with self.assertRaisesRegex(ValueError,"SUCCESSOR_REFUSED"):
                    _archived_constructor_control(fd,True)
                for name in ("prior-consumed-grant.json","prior-startup-status.json",
                             "original-installed-profile.json","original-startup-status.json"):
                    (root/name).touch()
                self.assertIs(_archived_constructor_control(fd,True),True)
                self.assertIs(_archived_constructor_control(fd,False),False)
                (root/"epoch.json").touch()
                with self.assertRaisesRegex(ValueError,"SUCCESSOR_REFUSED"):
                    _archived_constructor_control(fd,True)
            finally:os.close(fd)

    def test_constructor_renews_rotated_file_only_on_same_publisher_directory(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from runtime_support.paper.a1_supervisor_runtime import _open_current_publication, PUBLIC_PATH
        with TemporaryDirectory() as temp:
            source=Path(temp)/"public";source.mkdir()
            pub=source/"published";pub.mkdir()
            latest=pub/"latest.json";latest.write_bytes(b"generation one")
            expected=[source.stat().st_dev,source.stat().st_ino,pub.stat().st_dev,pub.stat().st_ino]
            before=os.open(latest,os.O_RDONLY)
            try:
                stage=pub/"next.json";stage.write_bytes(b"generation two");stage.replace(latest)
                after=_open_current_publication(str(source),expected,PUBLIC_PATH)
                try:
                    self.assertFalse(os.path.samestat(os.fstat(before),os.fstat(after)))
                    self.assertEqual(os.read(after,100),b"generation two")
                finally:os.close(after)
                latest.unlink();latest.symlink_to(pub/"missing.json")
                with self.assertRaises(OSError):_open_current_publication(str(source),expected,PUBLIC_PATH)
                pub.rename(source/"former");pub.mkdir();(pub/"latest.json").write_bytes(b"foreign mount")
                with self.assertRaisesRegex(ValueError,"PUBLICATION_MOUNT_REFUSED"):
                    _open_current_publication(str(source),expected,PUBLIC_PATH)
            finally:os.close(before)

    def test_constructor_preissue_allows_vfs_copy_budget_only_for_exact_public_probe(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from runtime_support.paper.a1_supervisor_runtime import _call,classifier_probe_argv
        image="sha256:"+"f"*64
        vfs=classifier_probe_argv(image,"new-private-control",constructor=True)
        previous=classifier_probe_argv(image,"new-private-control")
        for argv,deadline in ((vfs,120),(previous,20),(("start","f"*64),20),
                              (vfs[:-1]+("print('not a trusted probe')",),20)):
            with patch("runtime_support.paper.a1_supervisor_runtime.subprocess.run",
                       return_value=SimpleNamespace(returncode=0,stdout=b"expected")) as invoked:
                self.assertEqual(_call(argv),b"expected")
                self.assertEqual(invoked.call_args.kwargs["timeout"],deadline)

    def test_constructor_retry_preissue_reads_public_time_and_classifier_without_state(self):
        from runtime_support.paper.a1_supervisor_runtime import classifier_probe_argv
        argv=classifier_probe_argv("sha256:"+"f"*64,"new-private-control",constructor=True)
        self.assertEqual(argv[argv.index("--network")+1],"none")
        self.assertEqual(argv.count("--mount"),1)
        self.assertIn("readonly,volume-nocopy",argv[argv.index("--mount")+1])
        self.assertNotIn("dst=/c11-paper",argv[argv.index("--mount")+1])
        calls=[]
        from types import SimpleNamespace
        from unittest.mock import patch
        def sync(origin,target):
            calls.append((origin,target))
            return {"status":200},b'{"serverTime":1234}'
        def classifier(transport):
            self.assertIs(transport,sync)
            calls.append(("classifier","verified"))
            return SimpleNamespace(verified=True)
        source=compile(argv[-1],"<preissue>","exec")
        from contextlib import redirect_stdout
        from io import StringIO
        with patch.dict("sys.modules",{"supervisor_relay":SimpleNamespace(sync=sync),
                                       "public_market":SimpleNamespace(fetch_via_relay=classifier)}):
            with redirect_stdout(StringIO()) as out:
                exec(source,{})
            self.assertEqual(out.getvalue(),"C11_PREISSUE_CLASSIFIER_PASS\n")
        self.assertEqual(calls,[("classifier","verified"),("futures","/fapi/v1/time")])

    def test_constructor_refusal_receipt_rejects_any_native_run_or_extra_status(self):
        import json
        from runtime_support.paper.a1_supervisor_successor import verify_constructor_refusal_receipt
        def receipt(values):
            return b"\n".join(json.dumps(
                {"schema":"c11-reviewed-startup-info-v1","state":state},
                separators=(",",":")).encode() for state in values)
        states=["VERIFIED_FRESH_REVIEW_ENTERING_EXCLUSIVE_STATE",
                "PAPER_STARTUP_REFUSED_NATIVE_WORKER_CONSTRUCTOR_OTHER_STARTUP_ERROR",
                "PAPER_STARTUP_REFUSED_OR_STOPPED"]
        verify_constructor_refusal_receipt(receipt(states))
        for altered in (states[1:], states+[states[-1]], states[:1]+["NATIVE_RUN_ENTERED"]+states[1:],
                        states[:1]+["PAPER_STARTUP_REFUSED_NATIVE_WORKER_RUN_OTHER_STARTUP_ERROR"]+states[2:]):
            with self.assertRaisesRegex(ValueError,"PAPER_SUPERVISOR_SUCCESSOR_REFUSED"):
                verify_constructor_refusal_receipt(receipt(altered))

    def test_first_refusal_recovery_binds_old_oci_and_exact_empty_classifier_probe(self):
        import json
        from copy import deepcopy
        from runtime_support.paper.a1_supervisor_runtime import classifier_probe_argv
        from runtime_support.paper.a1_supervisor_successor import validate_source_receipt,FAILURE
        original={"Id":"a"*64,"State":{"Status":"exited","Running":False,"ExitCode":2,
                                         "Pid":0,"FinishedAt":"2026-01-01T00:00:01Z"},
                  "Config":{"Entrypoint":["python","-B","/opt/c11_owned_modules/release_stage.py"],
                           "User":"1000:2000","Env":["HOME=/home/ftuser"]},
                  "HostConfig":{"ReadonlyRootfs":True},"Mounts":[
                    {"Destination":"/c11-paper","RW":True,"Name":"same-ledger","Type":"volume","Source":"/fixtures/state"},
                    {"Destination":"/oi20-docker-publication","RW":False,"Name":"same-pub","Type":"volume","Source":"/fixtures/oi20"},
                    {"Destination":"/run/c11-paper-supervisor","RW":False,"Name":"first-control","Type":"volume","Source":"/fixtures/control"}]}
        new=deepcopy(original);new.update(Id="b"*64,State={"Status":"created","Running":False})
        new["Mounts"][2].update(Name="new-control",Source="/fixtures/newcontrol")
        # Docker creates an explicit false for a previous null on this
        # matched host. Both retain the default OOM-kill protection.
        original["HostConfig"]["OomKillDisable"]=None
        new["HostConfig"]["OomKillDisable"]=False
        def lines(values):
            return "\n".join(json.dumps(dict(schema="c11-reviewed-startup-info-v1",state=v),
                                       separators=(",",":")) for v in values).encode()
        labels=["VERIFIED_FRESH_REVIEW_ENTERING_EXCLUSIVE_STATE",FAILURE,"PAPER_STARTUP_REFUSED_OR_STOPPED"]
        self.assertEqual(validate_source_receipt(original,new,lines(labels)),"a"*64)
        for prior, candidate, receipt in (
              (original|{"State":original["State"]|{"Running":True}},new,lines(labels)),
              (original|{"State":original["State"]|{"Pid":7}},new,lines(labels)),
              (original,new|{"Id":"a"*64},lines(labels)),
              (original,new|{"HostConfig":new["HostConfig"]|{"OomKillDisable":True}},lines(labels)),
              (original,new|{"HostConfig":new["HostConfig"]|{"OomKillDisable":0}},lines(labels)),
              (original,new|{"HostConfig":new["HostConfig"]|{"OomKillDisable":"false"}},lines(labels)),
              (original,new|{"HostConfig":new["HostConfig"]|{"ReadonlyRootfs":False}},lines(labels)),
              (original|{"HostConfig":original["HostConfig"]|{"OomKillDisable":True}},
               new|{"HostConfig":new["HostConfig"]|{"OomKillDisable":True}},lines(labels)),
              (original,new|{"Mounts":original["Mounts"]},lines(labels)),
              (original,new|{"Mounts":new["Mounts"][:2]+[new["Mounts"][2]|{"RW":True}]},lines(labels)),
              (original,new|{"Mounts":[{"Destination":"/different","RW":True}]},lines(labels)),
              (original,new,lines(labels[:1]+["NATIVE_RUN_ENTERED"]+labels[1:])),
              (original,new,lines(labels[:1]+["PAPER_STARTUP_REFUSED_NAT_WORKER_OTHER_STARTUP_ERROR"]+labels[2:]))):
            with self.assertRaisesRegex(ValueError,"PAPER_SUPERVISOR_SUCCESSOR_REFUSED"):
                validate_source_receipt(prior,candidate,receipt)
        argv=classifier_probe_argv("sha256:"+"f"*64,"same-control")
        self.assertEqual(argv[argv.index("--network")+1],"none")
        self.assertIn("--read-only",argv)
        self.assertEqual(argv.count("--mount"),1)
        self.assertIn("type=volume,src=same-control,dst=/run/c11-paper-supervisor,readonly,volume-nocopy",argv)
        self.assertNotIn("dst=/c11-paper,"," ".join(argv))
        self.assertIn("fetch_via_relay(sync).verified",argv[-1])
        with self.assertRaises(ValueError):
            classifier_probe_argv("sha256:"+"f"*64,"escape,dst=/other")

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

class AssetProbeVfs(TestCase):
    def test_exact_only(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from runtime_support.paper import a1_fresh_install_bridge as b
        from runtime_support.paper.a1_supervisor_runtime import _call
        argv=b.exact_activation_asset_probe('sha256:'+'a'*64)
        for candidate,deadline in (
            (argv,120),
            (argv[:-1]+("print('not the verifier')",),20),
            (argv[:4]+('--mount','type=volume,src=x,dst=/c11-paper')+argv[4:],20),
            (tuple('bridge' if x=='none' else x for x in argv),20),
            (argv[:-4]+('latest',)+argv[-3:],20),
            (('create','sha256:'+'a'*64),20)):
            with self.subTest(candidate=candidate), patch(
                'runtime_support.paper.a1_supervisor_runtime.subprocess.run',
                return_value=SimpleNamespace(returncode=0,stdout=b'expected')) as p:
                self.assertEqual(_call(candidate),b'expected')
                self.assertEqual(p.call_args.kwargs['timeout'],deadline)

    def test_timeout_token_and_required_exact_native_success(self):
        from subprocess import TimeoutExpired
        from runtime_support.paper import a1_fresh_install_bridge as b
        def timeout(argv): raise TimeoutExpired(argv,20)
        with self.assertRaisesRegex(ValueError,'C11_FINAL_ACTIVATION_ASSET_CHECK_TIMEOUT'):
            b.verify_activation_asset_probe('sha256:'+'a'*64,call=timeout)
        with self.assertRaisesRegex(ValueError,'C11_FINAL_ACTIVATION_ASSET_CHECK_FAILED'):
            b.verify_activation_asset_probe('sha256:'+'a'*64,call=lambda _:b'not attested')
        b.verify_activation_asset_probe('sha256:'+'a'*64,
            call=lambda _:b'C11_FINAL_ACTIVATION_ASSETS_PRESENT\n')

class NativeSeedVfs(TestCase):
    def test_exact_empty_seed_only(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from runtime_support.paper import a1_fresh_install_bridge as b
        from runtime_support.paper.a1_supervisor_runtime import _call
        image='sha256:'+'a'*64
        volume='c11-fresh-'+'b'*16+'-'+'c'*16+'-state'
        argv,_=b.seed_and_create_argv(SimpleNamespace(profile_sha256='d'*64),image,volume,'unused')
        mount=argv.index('--mount')+1
        for candidate,deadline in (
            (argv,120),
            (argv[:mount]+(argv[mount].replace('-state','-control'),)+argv[mount+1:],20),
            (argv[:mount]+(argv[mount].replace('/c11-paper','/not-paper'),)+argv[mount+1:],20),
            (argv[:mount]+(argv[mount]+',readonly',)+argv[mount+1:],20),
            (argv[:mount-1]+('--mount','type=volume,src=extra,dst=/extra')+argv[mount-1:],20),
            (tuple('bridge' if s=='none' else s for s in argv),20),
            (tuple('latest' if s==image else s for s in argv),20),
            (argv[:-1]+('--not-fresh',),20),
            (('create',image),20), (('start','d'*64),20)):
            with self.subTest(candidate=candidate), patch(
                 'runtime_support.paper.a1_supervisor_runtime.subprocess.run',
                 return_value=SimpleNamespace(returncode=0,stdout=b'exact')) as p:
                self.assertEqual(_call(candidate),b'exact')
                self.assertEqual(p.call_args.kwargs['timeout'],deadline)

    def test_seed_timeout_and_missing_token(self):
        from subprocess import TimeoutExpired
        from runtime_support.paper import a1_fresh_install_bridge as b
        def timeout(argv): raise TimeoutExpired(argv,120)
        with self.assertRaisesRegex(ValueError,'C11_FRESH_NATIVE_SEED_TIMEOUT'):
            b.verify_seed_receipt(('fixture',),call=timeout)
        with self.assertRaisesRegex(ValueError,'C11_FRESH_NATIVE_SEED_FAILED'):
            b.verify_seed_receipt(('fixture',),call=lambda _:b'prefix C11_FRESH_EMPTY_NATIVE_SCHEMA_CREATED')
        b.verify_seed_receipt(('fixture',),call=lambda _:b'C11_FRESH_EMPTY_NATIVE_SCHEMA_CREATED\n')
