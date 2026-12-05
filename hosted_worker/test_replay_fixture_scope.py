"""Run the real replay dispatcher to Docker pull with offline command doubles."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("run-github-replay.sh").resolve()
DOUBLE = r"""#!/bin/sh
set -eu
name=${0##*/}
printf '%s %s\n' "$name" "$*" >> "$TRACE"
case "$name" in
    docker)
        [ "$1" = pull ] && exit 73
        exit 74
        ;;
esac
exit 0
"""


def prebuild(mode):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        for command in ("python3", "tar", "curl", "docker"):
            process = root / command
            process.write_text(DOUBLE)
            process.chmod(0o700)
        trace = root / "trace"
        result = subprocess.run(
            ["sh", str(SCRIPT), str(root / "out"), mode, str(root / "artifact")],
            env={**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "TRACE": str(trace)},
            capture_output=True, text=True, timeout=20, check=False,
        )
        if result.returncode != 73:
            raise AssertionError(f"expected to reach Docker pull; actual {result.returncode}: "
                                 f"{result.stdout} {result.stderr}")
        return trace.read_text().splitlines()


class ReplayFixtureScope(unittest.TestCase):
    def test_fast_package_uses_only_shared_reviewed_tapes(self):
        calls = prebuild("build-only")
        self.assertEqual(sum("fetch_release_fixture.py" in line for line in calls), 2)
        unexpected = [line for line in calls if line.startswith("curl ") or any(
            helper in line for helper in ("full_history_snapshot.py", "verify_public_archive_transport.py",
                                          "nov01_public_archive_fixture.py", "lista_public_tape.py"))]
        self.assertEqual(len(unexpected), 0,
                         f"build-only fetched or prepared full-test history: {unexpected[:1]}")

    def test_full_package_keeps_independent_history_verification(self):
        calls = prebuild("build")
        self.assertEqual(sum("fetch_release_fixture.py" in line for line in calls), 3)
        self.assertEqual(sum(line.startswith("curl ") for line in calls), 0)
        self.assertEqual(sum("c11-full-official-history-v1.tar.gz" in line for line in calls), 1)
        self.assertEqual(sum("nov01_public_archive_fixture.py" in line and "--verify-only" in line
                             for line in calls), 1)
        for helper in ("full_history_snapshot.py", "verify_public_archive_transport.py", "nov01_public_archive_fixture.py",
                       "lista_public_tape.py"):
            self.assertEqual(sum(helper in line for line in calls), 1, helper)


if __name__ == "__main__":
    unittest.main()
