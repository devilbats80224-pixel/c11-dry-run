"""Test-only wire contract: no signer, authority enrollment, marker or launch path."""
import ast
from hashlib import sha256
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import sys
import unittest

ROOT = (Path('/opt/c11_owned_modules') if os.environ.get('C11_TEST_PACKAGED_FRESH_EPOCH') == '1'
        else Path(__file__).resolve().parent / 'source/c11_owned_modules')
sys.path[:0] = [str(ROOT), str(ROOT.parent / 'c11_worker')]
from binding import canonical, load
from standing_release_receipt import BINDINGS, HASH_BINDINGS, IMAGE_BINDINGS, verify_with_signature

PURPOSE = 'paper_only_fresh_epoch'
SCHEMA = 'C11_PAPER_FRESH_EPOCH_DRAFT_V1'
MODE = 'FRESH_PAPER_EPOCH_V1'


def deliver_draft_for_tests(raw, signature, *, check_independent, expected, current_ms, spy):
    """Contract only. The callback represents an unavailable independently enrolled issuer."""
    if not check_independent(raw, signature):
        raise PermissionError('UNAUTHENTICATED')
    doc = load(raw, 8192)
    if (raw != canonical(doc) or set(doc) != {
            'schema', 'operation', 'fresh_scope', 'issued_ms', 'expires_ms'
    } or doc['schema'] != SCHEMA or doc['operation'] != PURPOSE
            or type(doc['issued_ms']) is not int or type(doc['expires_ms']) is not int
            or not 0 <= doc['issued_ms'] <= current_ms < doc['expires_ms'] <= doc['issued_ms'] + 120_000):
        raise PermissionError('PURPOSE_OR_TIME')
    scope = doc['fresh_scope']
    if (type(scope) is not dict or scope.get('mode') != MODE
            or sha256(canonical(scope)).hexdigest() != expected):
        raise PermissionError('SCOPE')
    return spy(scope)


class DraftWireContract(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.scope = dict(mode=MODE, wallet_usdt=1000, dry_run=True,
                          ledger_identity=[20, 30], lock_identity=[20, 31],
                          archive_identity=[20, 32], old_snapshot_receipt_sha='a'*64)
        self.doc = dict(schema=SCHEMA, operation=PURPOSE, fresh_scope=self.scope,
                        issued_ms=100, expires_ms=200)
        self.record = canonical(self.doc)
        self.sig = b'test-only-opaque-fixture'
        self.expected = sha256(canonical(self.scope)).hexdigest()

    def deliver(self, record=None, signature=None, *, now=150, permit_test_fixture=None):
        approved_bytes = self.record if permit_test_fixture is None else permit_test_fixture
        return deliver_draft_for_tests(
            self.record if record is None else record, self.sig if signature is None else signature,
            check_independent=lambda b, s: b == approved_bytes and s == self.sig,
            expected=self.expected, current_ms=now, spy=self.calls.append)

    def test_independent_fixture_gates_verifier(self):
        self.deliver()
        self.assertEqual(self.calls, [self.scope])

    def test_untrusted_altered_scope_does_not_reach_verifier(self):
        with self.assertRaisesRegex(PermissionError, 'UNAUTHENTICATED'):
            self.deliver(signature=b'private-input-is-not-auth')
        other = canonical(self.doc | {'fresh_scope': self.scope | {'ledger_identity': [20, 33]}})
        with self.assertRaisesRegex(PermissionError, 'UNAUTHENTICATED'):
            self.deliver(record=other)
        self.assertEqual(self.calls, [])

    def test_valid_authentication_does_not_override_expected_scope(self):
        for change in ({'mode': 'RESUME'}, {'wallet_usdt': 900}, {'dry_run': False},
                       {'old_snapshot_receipt_sha': 'b'*64}, {'lock_identity': [20, 33]}):
            altered = canonical(self.doc | {'fresh_scope': self.scope | change})
            with self.assertRaisesRegex(PermissionError, 'SCOPE'):
                self.deliver(record=altered, permit_test_fixture=altered)
        self.assertEqual(self.calls, [])

    def test_resume_or_expired_receipt_not_accepted(self):
        resume = canonical(self.doc | {'operation': 'paper_only_cutover'})
        with self.assertRaisesRegex(PermissionError, 'PURPOSE_OR_TIME'):
            self.deliver(record=resume, permit_test_fixture=resume)
        with self.assertRaisesRegex(PermissionError, 'PURPOSE_OR_TIME'):
            self.deliver(now=200)
        self.assertEqual(self.calls, [])

    def test_real_standing_checker_accepts_only_ordinary_purpose(self):
        key = b't'*32  # Recognizable public-format fixture, never enrolled.
        expected = {k:'b'*64 for k in HASH_BINDINGS} | {
            k:'sha256:'+'b'*64 for k in IMAGE_BINDINGS
        } | {'policy_revision': 1}
        self.assertEqual(set(expected), BINDINGS)
        d = expected | dict(schema='C11_PAPER_STANDING_RELEASE_V1',
            operation='paper_only_cutover', issuer=sha256(key).hexdigest(), issued_ms=100,
            expires_ms=200, owner_policy_since_ms=50, finish_checks_ms=75, nonce='a'*64)
        def accepts(x):
            return verify_with_signature(canonical(x), b'stub', key, expected, 150,
                                         verify_signature=lambda *_: True)
        self.assertTrue(accepts(d))
        self.assertFalse(accepts(d | {'operation': PURPOSE}))

    def test_real_docker_envelope_has_no_fresh_entry(self):
        # Load only the exact pure parser, not image boot-time imports.
        node = next(n for n in ast.parse((ROOT/'release_stage.py').read_text()).body
                    if isinstance(n, ast.FunctionDef) and n.name == '_paper_envelope_shape')
        ns = {}
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'release_stage.py', 'exec'), ns)
        check = ns[node.name]
        resume = dict(schema='C11_DOCKER_PAPER_ENVELOPE_V1', paper_record={}, history_quarantine=[])
        self.assertTrue(check(resume, detached=False))
        self.assertFalse(check(resume | {'fresh_scope': self.scope}, detached=True))
        self.assertFalse(check(resume | {'schema': SCHEMA}, detached=True))

    def test_actual_main_cli_denies_unenrolled_new_mode_and_does_not_write(self):
        # A synthetic sealed stage-pin module only lets the exact protected CLI
        # import in a fresh tree; it sets no authorized mode or signing identity.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pin = root / 'stage_pin.py'
            pin.write_text("RUNTIME_SHA='r'\nCATALOG_SHA='c'\nAUTH_SHA=None\n")
            before = {f.name: f.read_bytes() for f in root.iterdir()}
            for args in (['--fresh-paper-epoch'], ['--activate', '--fresh-paper-epoch']):
                with self.subTest(args=args):
                    proc = subprocess.run(
                        [sys.executable, '-B', str(ROOT/'release_stage.py'), *args],
                        cwd=root, env={'PYTHONPATH':os.pathsep.join((tmp,str(ROOT),
                                                  str(ROOT.parent/'c11_worker')))},
                        capture_output=True, check=False, timeout=5, text=True)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertIn('C11_NO_NEW_BAKED_OWNER_AUTHORIZATION_NO_OPERATIONAL_ENTRY',
                                  proc.stderr)
                    self.assertEqual(proc.stdout, '')
                    self.assertEqual({f.name:f.read_bytes() for f in root.iterdir()}, before)


if __name__ == '__main__':
    unittest.main()
