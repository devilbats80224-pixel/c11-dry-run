import unittest
from launch_plan import plan


class LaunchPlanTest(unittest.TestCase):
    args = dict(image="sha256:" + "f" * 64, name="paper-c11", state="paper-state",
                publication="public-feed", handoff="verified-input", network="public-egress")

    def test_stopped_arm64_candidate_only(self):
        argv = plan(**self.args)
        self.assertEqual(argv[:2], ["docker", "create"])
        for safety in ("--platform=linux/arm64", "--pull=never", "--read-only",
                       "--cap-drop=ALL", "--restart=no", "--pids-limit=64", "--memory-swap=1536m"):
            self.assertIn(safety, argv)
        mounts = [arg for arg in argv if arg.startswith("--mount=")]
        self.assertEqual(len(mounts), 3)
        self.assertEqual([arg for arg in mounts if not arg.endswith(",readonly")],
                         ["--mount=type=volume,src=paper-state,dst=/c11-paper"])
        self.assertFalse(any(arg.startswith(("--publish", "--privileged", "--env")) for arg in argv))

    def test_unsafe_inputs_rejected(self):
        for override in (dict(image="example:latest"), dict(network="host"),
                         dict(handoff="paper-state"), dict(state="/private/db"),
                         dict(name="x,readonly")):
            with self.subTest(override=override), self.assertRaises(ValueError):
                plan(**(self.args | override))
