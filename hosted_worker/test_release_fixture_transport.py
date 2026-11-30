"""Offline transport replay: a stale release redirect cannot change fixture bytes."""
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from hashlib import sha256
import json
import os
import textwrap
import unittest

ROOT = Path(__file__).resolve().parent
URL = ('https://github.com/devilbats80224-pixel/c11-dry-run/releases/download/'
       'c11-ci-replay-fixtures-v1/c11-ci-paper-replay-v1.tar.gz')
FAKE = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
trail = Path(os.environ['TEST_TRAIL'])
old = trail.read_text().splitlines() if trail.exists() else []
with trail.open('a') as out:
    out.write(json.dumps(args)+'\\n')
cases = json.loads(os.environ['TEST_RESPONSES'])
status,body,*host = cases[len(old)]
Path(args[args.index('--output')+1]).write_text(body)
print(status)
print('https://'+(host[0] if host else 'release-assets.githubusercontent.com')+'/fake-object?test-signed=evidence')
"""


class Transport(unittest.TestCase):
    def check_case(self, responses, allowed, calls, marker):
        with TemporaryDirectory() as root:
            scratch = Path(root)
            curl = scratch/'curl'
            curl.write_text(textwrap.dedent(FAKE))
            curl.chmod(0o700)
            trail = scratch/'calls.jsonl'
            output = scratch/'fixture.tgz'
            env = dict(os.environ, PATH=f'{root}:{os.environ["PATH"]}', TEST_TRAIL=str(trail),
                       TEST_RESPONSES=json.dumps(responses))
            got = run(['python3','-I','-B',str(ROOT/'fetch_release_fixture.py'),URL,
                       sha256(b'only the reviewed fixture').hexdigest(),str(output)],
                      capture_output=True,text=True,env=env,check=False)
            self.assertEqual(got.returncode == 0,allowed,got.stderr)
            self.assertIn(marker,got.stdout+got.stderr)
            self.assertEqual(output.exists(),allowed)
            if allowed:
                self.assertEqual(output.read_bytes(),b'only the reviewed fixture')
            attempts = [json.loads(line) for line in trail.read_text().splitlines()]
            self.assertEqual(len(attempts),calls)
            self.assertEqual(attempts[0][-1],URL)
            for args in attempts:
                self.assertIn('=https',args)
                self.assertNotIn('Authorization',str(args))
                self.assertNotIn('--insecure',args)
            if calls>1:
                self.assertTrue(attempts[1][-1].startswith(URL+'?c11_fetch_nonce='))
                self.assertIn('Cache-Control: no-cache',attempts[1])

    def test_stale_signed_redirect_readback(self):
        self.check_case([(618,'<h1>618 jwt:expired</h1>'),(200,'only the reviewed fixture')],
                        True,2,'C11_FIXTURE_PIN_VERIFIED')

    def test_other_failure_and_authorization_fail_closed(self):
        for code in [401,403,404,618]:
            self.check_case([(code,'different denial - not a signed URL expiry')],
                            False,1,'C11_FIXTURE_HTTP_REFUSED')

    def test_expiry_from_unrecognized_redirect_host_refused(self):
        self.check_case([(618,'jwt:expired','non-github.invalid')], False,1,'C11_FIXTURE_HTTP_REFUSED')

    def test_digest_mismatch_is_fatal_even_after_recovery(self):
        self.check_case([(618,'jwt:expired'),(200,'altered bytes')],
                        False,2,'C11_FIXTURE_DIGEST_MISMATCH')

    def test_retry_bounded(self):
        self.check_case([(618,'jwt:expired'),(618,'jwt:expired'),(618,'jwt:expired')],
                        False,3,'C11_FIXTURE_HTTP_REFUSED')


if __name__=='__main__':
    unittest.main()
