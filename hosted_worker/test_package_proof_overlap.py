"""Exercise the real package orchestration with deterministic offline case stubs."""
from pathlib import Path
import subprocess
import tempfile
import unittest

SHELL = Path(__file__).with_name("run-github-replay.sh")
DOUBLE = r"""
set -eu
out=$1
d=$2
package_entry() { echo entry; }
oct_night_historical() {
    touch "$out/oct-active"
    for delay in 1 2 3 4 5 6 7 8 9 10; do
        [ ! -f "$out/handoff-active" ] || break
        sleep .05
    done
    test -f "$out/handoff-active"
    echo historic
}
oct_night_native_settlement() { echo settlement; }
shell_handoff() { touch "$out/handoff-active"; echo handoff; return "$3"; }
set -- "$out" package-entry "$3"
"""


def run_case(handoff_rc):
    text = SHELL.read_text()
    start = text.index('case "$2" in package-entry)')
    end = text.index('    warm-missing-analysis)', start)
    case = text[start:end].replace('sh "$0" "$1-clean-handoff" warm-clean-restart "$3"',
                                    'shell_handoff "$1-clean-handoff" warm-clean-restart "$3"')
    with tempfile.TemporaryDirectory() as root:
        return subprocess.run(["sh", "-c", DOUBLE + case + "esac\n", "_",
                               root, str(SHELL.parent), str(handoff_rc)],
                              capture_output=True, text=True, check=False, timeout=5)


class PackageProofOverlap(unittest.TestCase):
    def test_october_and_isolated_handoff_overlap(self):
        result = run_case(0)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue({"historic", "settlement", "handoff"}.issubset(result.stdout.splitlines()))

    def test_failed_handoff_still_fails_the_gate(self):
        result = run_case(23)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("handoff", result.stdout)
        self.assertIn("historic", result.stdout)

if __name__ == "__main__":
    unittest.main()
