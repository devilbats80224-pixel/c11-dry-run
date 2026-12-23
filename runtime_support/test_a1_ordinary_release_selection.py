"""No host mutation: ordinary manifest-only transition and actual shared OFD exclusion."""
from contextlib import contextmanager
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
            for flag, route in (("--prepare-native-epoch","a1_fresh_install_bridge"),
                                ("--native-supervisor-start","a1_supervisor_runtime")):
                with patch.object(m,"release_serialization",busy), patch("sys.argv",["candidate.pyz",flag]), patch(
                        "runtime_support.paper."+route+".main",side_effect=AssertionError("handler reached")) as f:
                    with self.assertRaises(SystemExit) as caught:
                        exec(compile(entry,"__main__.py","exec"),{"__name__":"__main__"})
                    self.assertEqual(caught.exception.code,2)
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
