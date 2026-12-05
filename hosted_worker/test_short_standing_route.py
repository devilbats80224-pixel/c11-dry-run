"""Keep package-only host handoff independent from historic market replay."""
from pathlib import Path
import re
import subprocess
import unittest


class RouteTests(unittest.TestCase):
    def test_short_mode_invokes_exact_entry_and_standing_only(self):
        script=Path(__file__).with_name('run-github-replay.sh').read_text()
        part=re.search(r'(?m)^    standing-handoff\)\n(.*?)^        ;;$',script,re.S|re.M)
        self.assertIsNotNone(part)
        assert part
        route=part[1]
        p=subprocess.run(['sh','-ceu',
            'package_entry() { echo entry; }; standing_handoff() { echo standing; return "$1"; }; '
            'standing_handoff() { echo standing; return "$RESULT"; }; '+route],
            env={'RESULT':'0'},text=True,capture_output=True,check=False)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(p.stdout.splitlines(),['entry','standing','C11_STANDING_HANDOFF_EXACT_IMAGE_NO_HISTORICAL_REPLAY_PASS'])
        p=subprocess.run(['sh','-ceu','package_entry() { :; }; standing_handoff() { return 7; }; '+route],
                         capture_output=True,check=False)
        self.assertEqual(p.returncode,7)
        self.assertNotIn(b'_PASS',p.stdout)

if __name__=='__main__':
    unittest.main()
