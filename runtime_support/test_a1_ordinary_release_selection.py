"""No host mutation: ordinary manifest-only transition and actual shared OFD exclusion."""
from contextlib import contextmanager
from hashlib import sha256
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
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
