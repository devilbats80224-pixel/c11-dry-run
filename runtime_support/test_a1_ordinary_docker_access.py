import unittest
from runtime_support.paper.a1_ordinary_docker_access import validate_principals

POLICY={"owner":"ubuntu","uid":1001,"gid":1001,"group":"docker","docker_gid":999}
PASSWD="root:x:0:0:root:/root:/bin/bash\nubuntu:x:1001:1001:owner:/home/ubuntu:/bin/bash\n"
GROUP="root:x:0:\ndocker:x:999:ubuntu\n"
NSS="passwd: files systemd\ngroup: files systemd\n"


class OrdinaryDockerIdentity(unittest.TestCase):
    def test_exact_existing_owner_and_no_other_process_principal(self):
        validate_principals(POLICY,999,PASSWD,GROUP,NSS,(0,1001,1001,0))

    def test_extra_member_primary_gid_duplicate_nss_or_live_process_denied(self):
        cases=(
            (999,PASSWD,GROUP.replace("999:ubuntu","999:ubuntu,friend"),NSS,(1001,)),
            (999,PASSWD+"other:x:1250:999::/nonexistent:/bin/false\n",GROUP,NSS,(1001,)),
            (999,PASSWD+"other:x:1001:1002::/nonexistent:/bin/false\n",GROUP,NSS,(1001,)),
            (999,PASSWD,GROUP+"other:x:999:ubuntu\n",NSS,(1001,)),
            (999,PASSWD,GROUP,NSS.replace("files systemd","files sss"),(1001,)),
            (999,PASSWD,GROUP,NSS,(1001,1000)),
            (1000,PASSWD,GROUP,NSS,(1001,)),
        )
        for case in cases:
            with self.subTest(case=case),self.assertRaises(PermissionError):
                validate_principals(POLICY,*case)


class MigrationResume(unittest.TestCase):
    def test_actual_rename_interruption_denies_and_resumes_exact_bytes(self):
        from contextlib import contextmanager, ExitStack
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import os
        from runtime_support.paper import a1_ordinary_owner_migration as m
        c=m.change
        def read(fd,n):
            child=os.open(n,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
            with os.fdopen(child,"rb") as f:
                return f.read(),c._identity(os.fstat(f.fileno()))
        def package(fd,n):
            try:b,i=read(fd,n)
            except FileNotFoundError:return None
            return [c.digest(b),*i[:2]]
        with TemporaryDirectory() as tmp, ExitStack() as x:
            home=Path(tmp)
            fd=os.open(home,os.O_RDONLY|os.O_DIRECTORY);x.callback(os.close,fd)
            @contextmanager
            def lease():yield fd, lambda:None
            old=b"old actual package"; new=b"next actual package"
            installed=c.canonical({"profile":{"paper_only":True}})
            fence=c.canonical({"package_sha":c.digest(old)})
            plan={"schema":"C11_ORDINARY_OWNER_PACKAGE_REVIEW_V1","enrollment_sha":c.digest(fence),
                  "installed_sha":c.digest(installed),"previous":c.digest(old),"next":c.digest(new),"policy":POLICY,
                  "daemon":42,"daemon_pin":[1,2,3,4,5,6,7]}
            for n,b in ((m.LIVE,old),(m.NEXT,new),(m.REVIEW,c.canonical(plan)),(c.PROFILE,installed)):
                c._write_new(fd,n,b)
            for mod,key,value in ((m,"_package",package),(c,"INSTALL",home),(c,"_read",read),
                                  (c,"release_serialization",lease),(c,"require_clear_selection",lambda _:None),
                                  (m,"require_terminal_entry",lambda _:fence),(m,"require_no_legacy_launch_entry",lambda:None),
                                  (m,"require_ordinary_daemon",lambda *args:None)):
                x.enter_context(patch.object(mod,key,value))
            previous=package(fd,m.LIVE)
            successor=package(fd,m.NEXT)
            self.assertEqual(m.effective_package(fd,fence),(previous[0],None))
            sync=os.fsync
            def fault(d):
                # First durable fixed-path rename is the only injected fault;
                # no fake package hashes or manually fabricated intent.
                if d==fd and not (home/m.LIVE).exists() and (home/m.NEXT).exists():
                    raise OSError("post-retirement fsync")
                return sync(d)
            with patch("sys.argv",[str(home/m.NEXT)]),patch.object(m.os,"fsync",fault):
                with self.assertRaisesRegex(OSError,"post-retirement"):
                    m.migrate()
            self.assertIsNone(package(fd,m.LIVE))
            with self.assertRaises(PermissionError):m.effective_package(fd,fence)
            with patch("sys.argv",[str(home/m.NEXT)]):
                self.assertEqual(m.migrate(resume=True)["package_sha"],successor[0])
            self.assertEqual(m.effective_package(fd,fence),(successor[0],POLICY))
            self.assertEqual(package(fd,"ordinary-owner.previous."+previous[0]+".pyz"),previous)
            self.assertEqual(read(fd,c.PROFILE)[0],installed)
