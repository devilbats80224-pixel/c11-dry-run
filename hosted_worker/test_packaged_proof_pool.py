"""Small deterministic test of the actual CI shell pool and typed failure propagation."""
import subprocess
import tempfile
from pathlib import Path
import unittest

POOL=Path(__file__).with_name('packaged_proof_pool.sh')


class PoolTest(unittest.TestCase):
    def check(self, mode):
        script=r'''
. "$1"
area=$2
export area mode=$3
case_test() {
  test -n "$GITHUB_STEP_SUMMARY"
  touch "$area/$1.active"
  if [ "$1" = a ]; then
    for i in 1 2 3 4 5 6 7 8 9 10; do
      if [ -f "$area/b.active" ]; then break; fi
      sleep .03
    done
    test -f "$area/b.active" || return 31
  fi
  if [ "$1" = a ] && [ "$mode" = refill ]; then
    for i in 1 2 3 4 5 6 7 8 9 10; do
      if [ -f "$area/c.active" ]; then break; fi
      sleep .03
    done
    test -f "$area/c.active" || return 32
  fi
  echo "LOG $1"
  if [ "$mode" = fail ] && [ "$1" = b ]; then
    echo b-typed-failure > "$GITHUB_STEP_SUMMARY"
    return 17
  fi
}
parent_summary="$area/summary"
package_pool 2 "$area/logs" "$parent_summary" case_test a b c
'''
        with tempfile.TemporaryDirectory() as p:
            r=subprocess.run(['sh','-ec',script,'_',str(POOL),p,mode],
                             text=True,capture_output=True,timeout=5)
            return r, Path(p,'summary').read_text() if Path(p,'summary').exists() else ''

    def test_overlap_and_no_test_omitted(self):
        r,_=self.check('pass')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines(),['LOG a','LOG b','LOG c'])

    def test_idle_worker_refills_while_other_is_still_active(self):
        r,_=self.check('refill')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(r.stdout.splitlines(),['LOG a','LOG b','LOG c'])

    def test_failure_summary_and_remaining_case(self):
        r,summary=self.check('fail')
        self.assertNotEqual(r.returncode,0)
        self.assertIn('LOG c',r.stdout)
        self.assertIn('b-typed-failure',summary)

if __name__=='__main__':
    unittest.main()
