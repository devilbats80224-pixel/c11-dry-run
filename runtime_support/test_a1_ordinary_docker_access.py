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
            for n,b in ((m.LIVE,old),(m.NEXT,new),(m.REVIEW,c.canonical(plan)),(c.PROFILE,installed),
                        (m.FENCE,fence),(m.ENTRY_PENDING,b"existing pending receipt")):
                c._write_new(fd,n,b)
            c._write_new(fd,m.ENTRY_COMMITTED,c.canonical(m.entry_terminal_body(read(fd,m.ENTRY_PENDING),read(fd,m.FENCE))))
            for mod,key,value in ((m,"_package",package),(c,"INSTALL",home),(c,"_read",read),
                                  (c,"release_serialization",lease),(c,"require_clear_selection",lambda _:None),
                                  (m,"require_no_legacy_launch_entry",lambda:None),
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
            with self.assertRaises(FileNotFoundError):m.require_terminal_entry(fd)
            with self.assertRaises(PermissionError):m.effective_package(fd,fence)
            with patch("sys.argv",[str(home/m.NEXT)]):
                self.assertEqual(m.migrate(resume=True)["package_sha"],successor[0])
            self.assertEqual(m.effective_package(fd,fence),(successor[0],POLICY))
            self.assertEqual(package(fd,"ordinary-owner.previous."+previous[0]+".pyz"),previous)
            self.assertEqual(read(fd,c.PROFILE)[0],installed)


class ReadonlyPublicActivation(unittest.TestCase):
    def test_exact_public_listener_and_no_other_root_peer(self):
        from unittest.mock import patch
        from runtime_support.paper import a1_ordinary_docker_access as d
        pins={12:tuple(range(1,8)),43:tuple(range(2,9))}
        evidence=("bound unit",88)
        header="Num RefCount Protocol Flags Type St Inode Path\n"
        listener="AAA 00000003 00000000 00010000 0001 01 88 /run/docker.sock\n"
        self.assertEqual(d.listener_inode(header+listener),88)
        for broken in ("",listener+listener,listener.replace("00010000","00000000"),
                       listener.replace("/run/docker.sock","/run/foreign.sock")):
            with self.assertRaises(PermissionError):
                d.listener_inode(header+broken)
        def exact(_pins,*,ordinary_policy):
            self.assertEqual(_pins,pins)
            self.assertIsNone(ordinary_policy(43,pins[43])) # private still direct stock peer check
            verify=ordinary_policy(12,pins[12])
            for wrong in ((2,0,0),(1,1000,0),(1,0,999),(12,0,0)):
                with self.assertRaises(PermissionError): verify(wrong)
            verify((1,0,0))
            return {"readonly":"exact"}
        with patch.object(d,"_public_activation",return_value=evidence),patch(
                "runtime_support.paper.a1_owner_daemon_inventory._installed_snapshot",side_effect=exact):
            self.assertEqual(d.ordinary_snapshot(pins,43),{"readonly":"exact"})
        with patch.object(d,"_public_activation",side_effect=(evidence,("foreign listener",89))),patch(
                "runtime_support.paper.a1_owner_daemon_inventory._installed_snapshot",side_effect=exact):
            with self.assertRaises(PermissionError): d.ordinary_snapshot(pins,43)


class ScopedOtherDaemon(unittest.TestCase):
    def test_public_other_paper_bound_but_private_extra_or_shared_lineage_denied(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from runtime_support.paper import a1_ordinary_docker_access as d
        with TemporaryDirectory() as t:
            parent=Path(t).resolve()
            for n in ("active","other","other_volume"):
                (parent/n).mkdir()
            root=Path("/")
            s=(parent/"active").stat()
            snap={1:{"containers":{},"volumes":{}},
                  2:{"containers":{"a":("running",(("volume",str(parent/"other_volume"),"/c11-paper",True,"v"),))},
                     "volumes":{"v":("local",str(parent/"other_volume"),(("type","bind"),("o","bind"),("device",str(parent/"other"))))}}}
            same=dict(owner=1,namespace_roots={1:root,2:root},state_chain=((s.st_dev,s.st_ino),))
            original=d.disjoint_public_paper_digest(snap,**same)
            d.require_private_paper_custody(snap,1)
            snap[2]["containers"]["a"]=("created",snap[2]["containers"]["a"][1])
            self.assertNotEqual(d.disjoint_public_paper_digest(snap,**same),original)
            snap[1]["containers"]["foreign"]=snap[2]["containers"]["a"]
            with self.assertRaises(PermissionError):d.require_private_paper_custody(snap,1)
            snap[2]["volumes"]["v"]=("local",str(parent/"other_volume"),(("type","bind"),("o","bind"),("device",str(parent/"active"))))
            with self.assertRaises(PermissionError):d.disjoint_public_paper_digest(snap,**same)


class LivePaperSnapshot(unittest.TestCase):
    def test_real_sqlite_logical_pending_guard_and_inode(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import sqlite3, os
        from runtime_support.paper import a1_ordinary_docker_access as d
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            t=root/"trades.c11.paper.sqlite"
            i=root/"intents.sqlite"
            with sqlite3.connect(t) as db:
                db.executescript("CREATE TABLE trades(is_open INT); INSERT INTO trades VALUES(1); CREATE TABLE orders(ft_is_open INT);")
            with sqlite3.connect(i) as db:
                db.executescript("CREATE TABLE intents(ref,kind); CREATE TABLE c11_paper_buy_precommit(id);"
                                 "CREATE TABLE c11_route_exit(ref); CREATE TABLE c11_slot_claim(close_ms);"
                                 "INSERT INTO c11_slot_claim VALUES(NULL);")
            for p in (t,i):p.chmod(0o600)
            kwargs={"owner":os.getuid(),"group":os.getgid()}
            seen=[]
            def reobserve():seen.append(True)
            self.assertEqual(d.live_paper_quiescence(root,reobserve,**kwargs)["held"],1)
            self.assertEqual(len(seen),3)
            with sqlite3.connect(i) as db:db.execute("INSERT INTO intents VALUES(NULL,'entry')")
            with self.assertRaises(PermissionError):d.live_paper_quiescence(root,reobserve,**kwargs)
