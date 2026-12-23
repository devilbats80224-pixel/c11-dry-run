"""No host mutation: ordinary manifest-only transition and actual shared OFD exclusion."""
from contextlib import contextmanager, redirect_stderr
import io
from hashlib import sha256
import fcntl
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from runtime_support.paper import a1_ordinary_release_selection as m
from release_regressions.package_a1_fresh_boot import build


def form(image="a", manifest="b", **delta):
    p = dict(schema="C11_SUPERVISOR_INSTALL_V1", installation_id="c"*64, manifest=manifest*64,
             catalog="d"*64, public_mount=[1,2,3,4], paper_only=True)
    p.update(delta)
    return m.canonical(dict(worker_image="sha256:"+image*64, environment_sha256="e"*64,
                            public_network="approved", profile=p, profile_sha256=sha256(m.canonical(p)).hexdigest(),
                            publisher_image="sha256:"+"f"*64, publisher_volume="existing",
                            publisher_relative_path="published"))


class OrdinarySelection(unittest.TestCase):
    def test_closed_manifest_only_transition(self):
        old, new = form(), form("1", "2")
        self.assertEqual(m.profile_transition(old, new)[1]["worker_image"], "sha256:"+"1"*64)
        self.assertEqual(m.profile_transition(new, old)[1]["worker_image"], "sha256:"+"a"*64)
        for row in (old, form("1","2",installation_id="0"*64), form("1","2",catalog="0"*64),
                    form("1","2",public_mount=[1,2,3,True]), form("1","2",paper_only=False),
                    form("1","2",market="extra"), new+b"\n"):
            with self.subTest(row=row), self.assertRaises(PermissionError):
                m.profile_transition(old,row)

    def test_exact_packaged_route_denies_before_ordinary_operation(self):
        # Real packaged entry was previously unguarded. Instrument only the fixed
        # owner lease: verify the exact archive dispatch won't call either handler.
        from zipfile import ZipFile
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"candidate.pyz"
            build(p, supervisor=True)
            with ZipFile(p) as z:
                entry=z.read("__main__.py")
                self.assertIn(b"runtime_support/paper/a1_ordinary_release_selection.py", b"\n".join(
                    n.encode() for n in z.namelist()))
            @contextmanager
            def busy():
                raise BlockingIOError()
                yield
            for flag, route, refusal in (("--prepare-native-epoch","a1_fresh_install_bridge","C11_A1_INSTALL_BRIDGE_REFUSED"),
                ("--native-supervisor-start","a1_supervisor_runtime","PAPER_SUPERVISOR_REFUSED")):
                err=io.StringIO()
                with redirect_stderr(err), patch.object(m,"release_serialization",busy), patch("sys.argv",["candidate.pyz",flag]), patch(
                        "runtime_support.paper."+route+".main",side_effect=AssertionError("handler reached")) as f:
                    with self.assertRaises(SystemExit) as caught:
                        exec(compile(entry,"__main__.py","exec"),{"__name__":"__main__"})
                    self.assertEqual(caught.exception.code,2)
                    self.assertEqual(err.getvalue().strip(),refusal)
                    f.assert_not_called()

    def test_packaged_owner_install_rejects_all_caller_configuration(self):
        from zipfile import ZipFile
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"candidate.pyz"
            build(p, supervisor=True)
            with ZipFile(p) as z: entry=z.read("__main__.py")
            with patch("sys.argv",["candidate.pyz","--install-ordinary-release","foreign-profile.json"]), patch(
                    "runtime_support.paper.a1_ordinary_owner_install.select",
                    side_effect=AssertionError("unexpected installation")) as selected:
                with self.assertRaises(SystemExit) as caught:
                    exec(compile(entry,"__main__.py","exec"),{"__name__":"__main__"})
                self.assertEqual(caught.exception.code,2)
                selected.assert_not_called()

    def test_actual_atomic_compare_and_checkpoint_with_refused_changes(self):
        def read(fd, name):
            # Synthetic filesystem owner only; bytes, ino/ctime and atomic replacement are actual.
            child = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
            with os.fdopen(child,"rb") as handle:
                st=os.fstat(handle.fileno())
                assert m._identity(st) == m._identity(os.stat(name, dir_fd=fd, follow_symlinks=False))
                return handle.read(), m._identity(st)
        old,new=form(),form("1","2")
        with tempfile.TemporaryDirectory() as d:
            root=os.open(d,os.O_RDONLY|os.O_DIRECTORY)
            try:
                m._write_new(root,m.PROFILE,old)
                _, ident=read(root,m.PROFILE)
                def refuse():
                    raise PermissionError("independent proof absent")
                with patch.object(m,"_read",read):
                    with self.assertRaisesRegex(PermissionError,"independent proof absent"):
                        m.commit_verified_profile(root,lambda:None,old=old,expected_identity=ident,
                                                  candidate=new,final_owner_verification=refuse)
                    self.assertEqual(read(root,m.PROFILE),(old,ident))
                    self.assertEqual(m._journal(root)["phase"], "INTENT")
                    self.assertEqual(m.recover_verified_profile(root,lambda:None,expected_old_sha=m.digest(old),
                        expected_new_sha=m.digest(new),final_owner_verification=lambda:None),"ABORTED")
                    result=m.commit_verified_profile(root,lambda:None,old=old,expected_identity=ident,
                                                     candidate=new,final_owner_verification=lambda:None)
                    self.assertEqual(result,m.digest(new))
                    self.assertEqual(read(root,m.PROFILE)[0],new)
                    self.assertEqual(read(root,"installed.before."+m.digest(old)+".json")[0],old)
                    with self.assertRaises(PermissionError):
                        m.commit_verified_profile(root,lambda:None,old=old,expected_identity=ident,
                                                  candidate=new,final_owner_verification=lambda:None)
            finally:
                os.close(root)

    def test_post_replace_sync_failure_blocks_launch_and_exact_recovery(self):
        @contextmanager
        def lease():
            yield root, lambda: None
        def read(fd, name):
            child=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
            with os.fdopen(child,"rb") as stream:
                return stream.read(),m._identity(os.fstat(stream.fileno()))

        old,new,foreign=form(),form("1","2"),form("3","4")
        for bad_config in (False, True):
            with self.subTest(foreign=bad_config), tempfile.TemporaryDirectory() as tmp:
                root=os.open(tmp,os.O_RDONLY|os.O_DIRECTORY)
                try:
                    m._write_new(root,m.PROFILE,old)
                    _, ident=read(root,m.PROFILE)
                    real_sync=os.fsync
                    def fail_after_replace(fd):
                        if fd==root and read(root,m.PROFILE)[0]==new:
                            raise OSError("post-replace directory sync injected")
                        return real_sync(fd)
                    with patch.object(m,"_read",read):
                        with patch.object(m.os,"fsync",fail_after_replace), self.assertRaisesRegex(
                                OSError,"post-replace directory sync injected"):
                            m.commit_verified_profile(root,lambda:None,old=old,expected_identity=ident,
                                                       candidate=new,final_owner_verification=lambda:None)
                        self.assertEqual(read(root,m.PROFILE)[0],new)
                        self.assertEqual(m._journal(root)["phase"],"INTENT")
                        with patch.object(m,"release_serialization",lease):
                            self.assertEqual(m.guarded_entry(lambda _: self.fail("unresolved intent must deny"),[]),2)
                        if bad_config:
                            m._write_new(root,"foreign",foreign)
                            os.replace("foreign",m.PROFILE,src_dir_fd=root,dst_dir_fd=root)
                            with self.assertRaises(PermissionError):
                                m.recover_verified_profile(root,lambda:None,expected_old_sha=m.digest(old),
                                    expected_new_sha=m.digest(new),final_owner_verification=lambda:None)
                            self.assertEqual(read(root,m.PROFILE)[0],foreign)
                            self.assertEqual(m._journal(root)["phase"],"INTENT")
                        else:
                            result=m.recover_verified_profile(root,lambda:None,expected_old_sha=m.digest(old),
                                expected_new_sha=m.digest(new),final_owner_verification=lambda:None)
                            self.assertEqual(result,"COMMITTED")
                            m.require_clear_selection(root)
                            self.assertEqual(read(root,"installed.before."+m.digest(old)+".json")[0],old)
                finally:
                    os.close(root)

    def test_last_owner_observation_occurs_after_durable_intent(self):
        old,new=form(),form("1","2")
        with tempfile.TemporaryDirectory() as tmp:
            root=os.open(tmp,os.O_RDONLY|os.O_DIRECTORY)
            try:
                def read(fd,name):
                    c=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
                    with os.fdopen(c,"rb") as f:
                        return f.read(),m._identity(os.fstat(f.fileno()))
                m._write_new(root,m.PROFILE,old)
                actual_sync=os.fsync
                synced=[]
                def sync(fd):
                    actual_sync(fd)
                    if fd==root:
                        row=m._journal(root)
                        if row is not None and row["phase"]=="INTENT":
                            synced.append("cross-daemon-drift-after-intent")
                def observe():
                    self.assertEqual(synced,["cross-daemon-drift-after-intent"])
                    raise PermissionError("actual daemon changed during intent sync")
                with patch.object(m,"_read",read),patch.object(m.os,"fsync",sync):
                    with self.assertRaisesRegex(PermissionError,"actual daemon changed"):
                        m.commit_verified_profile(root,lambda:None,old=old,
                            expected_identity=read(root,m.PROFILE)[1],candidate=new,final_owner_verification=observe)
                    self.assertEqual(read(root,m.PROFILE)[0],old)
                    self.assertEqual(m._journal(root)["phase"],"INTENT")
            finally:
                os.close(root)

    def test_external_full_restore_real_sqlite_and_no_pending_orders(self):
        import io
        import sqlite3
        import tarfile
        from runtime_support.paper import a1_ordinary_external_restore as restore
        from runtime_support.paper.a1_ordinary_owner_install import NAMES
        epoch="a"*32
        device="00000000-0000-0000-0000-000000000001"
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            real=p/"archive"
            real.mkdir()
            fd=os.open(real,os.O_RDONLY|os.O_DIRECTORY)
            try:
                def make_archive(orders):
                    path=real/(epoch+"-ordinary-final-recovery.tar")
                    with tarfile.open(path,"w") as out:
                        for name in sorted(NAMES):
                            if name.endswith(".sqlite"):
                                q=p/name
                                q.unlink(missing_ok=True)
                                with sqlite3.connect(q) as sql:
                                    if name=="trades.c11.paper.sqlite":
                                        sql.executescript("CREATE TABLE trades(is_open INTEGER); INSERT INTO trades VALUES (1);"
                                            "CREATE TABLE orders(ft_is_open INTEGER);")
                                        sql.execute("INSERT INTO orders VALUES (?)",(orders,))
                                    elif name=="intents.sqlite":
                                        sql.executescript("CREATE TABLE intents(ref TEXT,kind TEXT);"
                                            "CREATE TABLE c11_paper_buy_precommit(x); CREATE TABLE c11_route_exit(ref TEXT);"
                                            "CREATE TABLE c11_slot_claim(close_ms INTEGER); INSERT INTO c11_slot_claim VALUES (NULL);")
                                    else:
                                        sql.execute("CREATE TABLE sample(value)")
                                raw=q.read_bytes()
                            else:
                                raw=b"" if name.endswith(".lock") else b"{}"
                            info=tarfile.TarInfo(name);info.size=len(raw);info.uid=1000;info.gid=2000;info.mode=0o600
                            out.addfile(info,io.BytesIO(raw))
                    path.chmod(0o600)
                    return m.digest(path.read_bytes())
                with patch.object(restore,"_verify_external_directory",return_value=(real,(real.stat().st_dev,real.stat().st_ino))):
                    def run(expected):
                        return restore.verify_external_final_archive(fd,approved_mount=d,approved_uuid=device,epoch=epoch,archive_sha=expected)
                    archive=make_archive(0)
                    receipt=run(archive)
                    self.assertEqual((len(receipt["files"]),receipt["database_count"],receipt["held"],receipt["orders"]),(len(NAMES),7,1,0))
                    with self.assertRaises(PermissionError):run("0"*64)
                    with self.assertRaises(PermissionError):run(make_archive(1))
                    self.assertEqual(len(list(real.iterdir())),1)
            finally:
                os.close(fd)

    def test_rollout_requires_exact_legacy_alias_inventory(self):
        from runtime_support.paper import a1_ordinary_owner_enroll as enroll
        with tempfile.TemporaryDirectory() as d:
            base=Path(d); active=base/"active"; archive=base/"archive"
            active.mkdir();archive.mkdir()
            n="a1-fresh-start-295.pyz";(active/n).write_bytes(b"exact")
            one=os.open(active,os.O_RDONLY|os.O_DIRECTORY); two=os.open(archive,os.O_RDONLY|os.O_DIRECTORY)
            try:
                wanted={n:m.digest(b"exact")}
                def proof(fd,name,expected,modes=(0o400,0o444)):
                    raw=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
                    with os.fdopen(raw,"rb") as f:
                        m.require(m.digest(f.read())==expected)
                        return m._identity(os.fstat(f.fileno()))
                with patch.object(enroll,"_root_program",proof):
                    self.assertEqual(enroll.legacy_exact(one,two,wanted),{n})
                    os.rename(n,n,src_dir_fd=one,dst_dir_fd=two)
                    self.assertEqual(enroll.legacy_exact(one,two,wanted),set())
                    original=[(archive/n).stat().st_dev,(archive/n).stat().st_ino]
                    review="a"*64
                    pending=dict(schema="C11_ORDINARY_OWNER_ENTRY_PREPARING_V1",review_sha=review,
                                 incumbent=[22,99],original_aliases={n:original})
                    self.assertEqual(enroll.check_resume_custody(pending,review,[22,99],one,two,wanted),set())
                    for process in ([23,99],[22,100]):
                        with self.assertRaises(PermissionError):
                            enroll.check_resume_custody(pending,review,process,one,two,wanted)
                        self.assertEqual((archive/n).stat().st_ino,original[1])
                    same=archive/"foreign"
                    same.write_bytes(b"exact")
                    os.replace(same,archive/n)
                    foreign_inode=(archive/n).stat().st_ino
                    self.assertNotEqual(foreign_inode,original[1])
                    with self.assertRaises(PermissionError):
                        enroll.check_resume_custody(pending,review,[22,99],one,two,wanted)
                    self.assertEqual((archive/n).stat().st_ino,foreign_inode)
                    (active/n).write_bytes(b"duplicate")
                    with self.assertRaises(PermissionError):enroll.legacy_exact(one,two,wanted)
            finally:
                os.close(two);os.close(one)

    def test_eligible_legacy_scheduled_invocation_refuses(self):
        from types import SimpleNamespace
        from runtime_support.paper import a1_ordinary_owner_enroll as enroll
        def run(argv, **kwargs):
            self.assertEqual(argv[:4],("/usr/bin/nsenter","--mount=/proc/1/ns/mnt","--","/usr/bin/systemctl"))
            if argv[4] in ("list-unit-files","list-units"):
                return SimpleNamespace(stdout=b"a1-c11-proof.service enabled\n")
            self.assertTrue(argv[-1].endswith("proof.service"))
            return SimpleNamespace(stdout=b"ExecStart=/protected/a1-fresh-start-295.pyz --native-supervisor-start\n")
        with patch.object(enroll.subprocess,"run",side_effect=run), patch.object(
                enroll,"host_scheduler_identity",return_value=("fixture",0,1,2,3,4)):
            with self.assertRaises(PermissionError):
                enroll.legacy_scheduler_snapshot()

    def test_uninstantiated_legacy_template_not_queried_but_instances_are(self):
        from types import SimpleNamespace
        from runtime_support.paper import a1_ordinary_owner_enroll as enroll
        queried=[]
        def run(argv,**kwargs):
            if argv[4]=="list-unit-files":
                return SimpleNamespace(stdout=b"trading-freqtrade@.service disabled enabled\n")
            if argv[4]=="list-units":
                return SimpleNamespace(stdout=b"trading-freqtrade@paper.service loaded active running\n")
            queried.append(argv[-1])
            return SimpleNamespace(stdout=b"ExecStart=/protected/a1-fresh-start-295.pyz --native-supervisor-start\n")
        with patch.object(enroll.subprocess,"run",side_effect=run),patch.object(
                enroll,"host_scheduler_identity",return_value=("fixture",0,1,2,3,4)):
            with self.assertRaises(PermissionError):enroll.legacy_scheduler_snapshot()
        self.assertEqual(queried,["trading-freqtrade@paper.service"])

    def test_fixed_read_only_scheduler_query_rejects_route_or_namespace_drift(self):
        from types import SimpleNamespace
        from runtime_support.paper import a1_ordinary_owner_enroll as enroll
        expected=("boot",0,1,2,3,4); wrong=("boot",0,1,3,3,4)
        with patch.object(enroll,"host_scheduler_identity",return_value=wrong),patch.object(
                enroll.subprocess,"run",side_effect=AssertionError("wrong host reached command")) as proc:
            with self.assertRaises(PermissionError):enroll.scheduler_query(enroll.LIVE_UNITS,expected)
            proc.assert_not_called()
        with patch.object(enroll,"host_scheduler_identity",return_value=expected),patch.object(
                enroll.subprocess,"run",side_effect=AssertionError("wrong query reached command")) as proc:
            for request in (("start","c11.service"),(*enroll.UNIT_SHOW,"--root=/foreign"),("list-units","--no-pager")):
                with self.assertRaises(PermissionError):enroll.scheduler_query(request,expected)
            proc.assert_not_called()
        with patch.object(enroll,"host_scheduler_identity",side_effect=(expected,wrong)),patch.object(
                enroll.subprocess,"run",return_value=SimpleNamespace(stdout=b"unsafe after drift")) as proc:
            with self.assertRaises(PermissionError):enroll.scheduler_query(enroll.LIVE_UNITS,expected)
            self.assertEqual(proc.call_args.args[0],("/usr/bin/nsenter","--mount=/proc/1/ns/mnt","--","/usr/bin/systemctl",*enroll.LIVE_UNITS))

    def test_interrupted_enrollment_fence_is_not_usable_until_exact_resume(self):
        from runtime_support.paper import a1_ordinary_owner_install as install
        from runtime_support.paper import a1_ordinary_owner_enroll as enroll
        with tempfile.TemporaryDirectory() as d:
            root=os.open(d,os.O_RDONLY|os.O_DIRECTORY)
            try:
                def read(fd,name):
                    c=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
                    with os.fdopen(c,"rb") as f:
                        return f.read(),m._identity(os.fstat(f.fileno()))
                @contextmanager
                def lease():
                    yield root,lambda:None
                pending={"proof":"synthetic"}
                fence=b"owner fence"
                m._write_new(root,install.ENTRY_PENDING,m.canonical(pending))
                sync=os.fsync
                def interrupt(fd):
                    if fd==root and m._named_exists(root,install.FENCE):
                        raise OSError("post-FENCE directory fsync interrupted")
                    sync(fd)
                with patch.object(m,"_read",read):
                    with patch.object(enroll.os,"fsync",interrupt), self.assertRaisesRegex(OSError,"post-FENCE"):
                        enroll.finalize_entry(root,pending,fence,resume=False,
                                              verify_final=lambda:self.fail("sync must occur before final proof"))
                    self.assertEqual(read(root,install.FENCE)[0],fence)
                    with self.assertRaises(FileNotFoundError):install.require_terminal_entry(root)
                    with patch.object(m,"release_serialization",lease):
                        self.assertEqual(m.guarded_entry(lambda _:self.fail("unfinished owner entry reached launch"),[]),2)
                    with self.assertRaises(PermissionError):
                        enroll.finalize_entry(root,pending,b"other",resume=True,
                                              verify_final=lambda:self.fail("foreign fence reached proof"))
                    calls=[]
                    enroll.finalize_entry(root,pending,fence,resume=True,verify_final=lambda:calls.append(True))
                    self.assertEqual(calls,[True])
                    self.assertEqual(install.require_terminal_entry(root),fence)
                    m._write_new(root,"same-bytes",fence)
                    os.replace("same-bytes",install.FENCE,src_dir_fd=root,dst_dir_fd=root)
                    with self.assertRaises(PermissionError):install.require_terminal_entry(root)
            finally:
                os.close(root)

    def test_busy_real_ofd_and_no_profile_replacement(self):
        # Real kernel flock over two separately opened descriptors, with only
        # host ownership metadata replaced to model the protected installed dir.
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            lock=root/m.LOCK
            lock.touch(mode=0o400)
            f1=os.open(lock,os.O_RDONLY)
            f2=os.open(lock,os.O_RDONLY)
            try:
                fcntl.flock(f1,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(f2,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with patch.object(m,"release_serialization",side_effect=BlockingIOError):
                    self.assertEqual(m.guarded_entry(lambda _: self.fail("busy guard entered handler"),[]),2)
            finally:
                os.close(f2)
                os.close(f1)


if __name__=="__main__":
    unittest.main()
