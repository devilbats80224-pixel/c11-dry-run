"""Regress exact pre-create scope; never call Docker or mount here."""
from pathlib import Path
from types import SimpleNamespace
import unittest

from runtime_support.paper.a1_fresh_install_bridge import DENIED,main,seed_and_create_argv,validate_engine


class InstallBridgeTests(unittest.TestCase):
    def test_private_engine_and_profile_are_mandatory(self):
        root=Path("/data/trading/c11-supervisor-fresh")
        engine={"DockerRootDir":str(root/"engine-data"),"OSType":"linux","Architecture":"aarch64"}
        net={"Name":"c11-fresh-internal","Internal":True,"Driver":"bridge","Scope":"local",
             "Ingress":False,"Containers":{}}
        profile=SimpleNamespace(public_network="c11-fresh-internal")
        rows=[["9 5 0:50 / /run rw,nosuid,nodev,noexec","tmpfs tmpfs rw"],
              [f"10 5 8:1 / {root} rw,nosuid,nodev,noexec","ext4 /dev/sda1 rw"]]
        self.assertTrue(validate_engine(engine,net,profile,rows,effective_run_id=9))
        for e,n,m in ((dict(engine,DockerRootDir="/var/lib/docker"),net,rows),
                      (engine,dict(net,Internal=False),rows),
                      (engine,dict(net,Containers={"other":{}}),rows),
                      (engine,net,[rows[0],[rows[1][0]+" shared:15",rows[1][1]]])):
            with self.assertRaisesRegex(ValueError,DENIED):
                validate_engine(e,n,profile,m,effective_run_id=9)
        self.assertEqual(main(["invalid"]),2)

    def test_selects_actual_visible_private_run_over_hidden_inherited_mount(self):
        root=Path("/data/trading/c11-supervisor-fresh")
        engine={"DockerRootDir":str(root/"engine-data"),"OSType":"linux","Architecture":"aarch64"}
        net={"Name":"c11-fresh-internal","Internal":True,"Driver":"bridge","Scope":"local",
             "Ingress":False,"Containers":{}}
        profile=SimpleNamespace(public_network="c11-fresh-internal")
        rows=[["872 5 0:50 / /run rw,nosuid,nodev,noexec","tmpfs tmpfs rw"],
              ["1063 872 0:61 / /run rw,nosuid,nodev,noexec","tmpfs tmpfs rw"],
              [f"1061 5 8:1 / {root} rw,nosuid,nodev,noexec","ext4 /dev/sda1 rw"]]
        self.assertTrue(validate_engine(engine,net,profile,rows,effective_run_id=1063))
        for rejected in (872,1060,None):
            with self.assertRaisesRegex(ValueError,DENIED):
                validate_engine(engine,net,profile,rows,effective_run_id=rejected)
        for replacement in ("1063 872 0:61 / /run rw,nosuid,nodev,noexec shared:100",
                            "1063 872 0:61 / /run rw,nosuid,nodev,noexec master:100"):
            with self.assertRaisesRegex(ValueError,DENIED):
                validate_engine(engine,net,profile,[rows[0],[replacement,rows[1][1]],rows[2]],
                                effective_run_id=1063)

    def test_seed_and_stopped_worker_have_disjoint_network_and_mount_rules(self):
        profile=SimpleNamespace(profile_sha256="1"*64)
        image="sha256:"+"0"*64
        seed,create=seed_and_create_argv(profile,image,"paper-state","paper-control")
        self.assertEqual(seed[0],"run")
        self.assertEqual(seed[seed.index("--network")+1],"none")
        self.assertTrue(all("publisher" not in arg and "paper-control" not in arg for arg in seed))
        self.assertEqual(create[0],"create")
        self.assertEqual(create[create.index("--network")+1],"c11-fresh-internal")
        self.assertEqual(create.count("--mount"),3)
        self.assertIn("type=volume,src=paper-control,dst=/run/c11-paper-supervisor,readonly,volume-nocopy",create)
        self.assertIn("type=volume,src=oi20-provider-publication-a1-v1,dst=/oi20-docker-publication,readonly,volume-nocopy",create)
        self.assertTrue(all(not any(word in arg.lower() for word in ("apikey","secret","docker.sock")) for arg in seed+create))

    def test_final_activation_probe_uses_exact_worker_verifier_without_mounts_or_network(self):
        from runtime_support.paper.a1_fresh_install_bridge import exact_activation_asset_probe
        image="sha256:"+"c"*64
        args=exact_activation_asset_probe(image)
        self.assertEqual(args[args.index("--network")+1],"none")
        self.assertNotIn("--mount",args)
        self.assertIn("--read-only",args)
        self.assertIn(image,args)
        self.assertIn("verify_activation_assets()",args[-1])
