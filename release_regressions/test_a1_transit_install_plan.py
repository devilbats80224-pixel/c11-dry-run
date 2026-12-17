import unittest
from a1_transit_install_plan import compile_plan, IMAGE, NAME

class Installer(unittest.TestCase):
    def test_stopped_install_is_isolated_and_rolls_back_only_owner_service(self):
        p=compile_plan()
        a=p["actions"]["create_stopped"]
        self.assertEqual(a[:2],["docker","create"])
        self.assertEqual(a[a.index("--network")+1],"none")
        self.assertEqual(a[a.index("--pull")+1],"never")
        self.assertIn("--read-only",a)
        self.assertIn(IMAGE,a)
        self.assertEqual(a.count("--mount"),2)
        for prohibited in ("--privileged","--publish","-p","--env","--volumes-from","--pid","/var/run/docker.sock","/c11-paper"):
            self.assertNotIn(prohibited,a)
        self.assertNotIn("-dev"," ".join(a))
        self.assertNotIn("0.0.0.0",p["host_config_render"])
        self.assertEqual(p["actions"]["stop_only_dedicated_candidate_no_data_delete"],["docker","stop",NAME])
        self.assertEqual(p["state"],"REVIEWED_PLAN_ONLY_NOT_AUTHORIZED")
