"""Verify the actual native fixture carrier without any signing or launch."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def canonical(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main(binary):
    pin = '046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c2964fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5'
    scope = dict(mode='FRESH_PAPER_EPOCH_V1', dry_run=True, wallet_usdt=1000,
                 old_snapshot_receipt_sha='1'*64, new_volume_identity='2'*64,
                 ledger_identity=[1, 11], lock_identity=[1, 12], archive_identity=[1, 13],
                 native_row_zero_proof_sha='3'*64, publication_binding='4'*64, generation_floor=21)
    fields = {k: str(i)*64 for i, k in enumerate(
        ('candidate_runtime', 'catalog_digest', 'ci_evidence', 'owner_nonce', 'policy_digest'), start=5)}
    fields.update(policy_revision=8, rollback_image='sha256:'+'a'*64)
    expected = dict(fields, scope=scope)
    ticket = dict(fields, scope_digest=digest(canonical(scope)), schema='C11_PAPER_FRESH_EPOCH_RELEASE_V1',
                  operation='paper_only_fresh_epoch', issuer=digest(bytes.fromhex(pin)),
                  issued_ms=999, expires_ms=1900)
    def seal(e=expected, t=ticket, p=pin):
        return canonical(dict(schema='C11_FRESH_EPOCH_ENVELOPE_PREFLIGHT_V1', release_pin=p,
                              expected=e, ticket_hex=canonical(t).hex()))
    def attempt(raw, args=('--validate-test-envelope',)):
        return subprocess.run([binary, *args], input=raw, capture_output=True, check=False)
    good = attempt(seal())
    assert good.returncode == 0, f'C11_FRESH_ENVELOPE_VALID_FIXTURE: {good.stderr!r}'
    assert good.stdout == b'C11_FRESH_EPOCH_ENVELOPE_PASS_NOT_AUTHORIZED\n'
    cases = {
        'wrong-purpose': seal(t=ticket|{'operation':'paper_only_cutover'}),
        'wrong-scope-digest': seal(t=ticket|{'scope_digest':'f'*64}),
        'stale-time': seal(t=ticket|{'expires_ms':1000}),
        'unbounded-time': seal(t=ticket|{'expires_ms':121000}),
        'wrong-intent': seal(t=ticket|{'owner_nonce':'a'*64}),
        'wrong-issuer': seal(t=ticket|{'issuer':'f'*64}),
        'invalid-key': seal(p='04'+'0'*128),
        'non-paper': seal(e=expected|{'scope':scope|{'dry_run':False}}),
        'bad-wallet-even-if-bound': seal(
            e=expected|{'scope':scope|{'wallet_usdt':2000}},
            t=ticket|{'scope_digest':digest(canonical(scope|{'wallet_usdt':2000}))}),
        'distinct-inodes-even-if-bound': seal(
            e=expected|{'scope':scope|{'archive_identity':[1, 12]}},
            t=ticket|{'scope_digest':digest(canonical(scope|{'archive_identity':[1, 12]}))}),
        'boolean-revision': seal(t=ticket|{'policy_revision':True}, e=expected|{'policy_revision':True}),
        'extra-ticket-field': seal(t=ticket|{'fork':True}),
        'noncanonical': seal()+b'\n',
        'oversize': b'x'*8193,
    }
    for name, raw in cases.items():
        actual = attempt(raw)
        assert (actual.returncode, actual.stdout) == (2, b''), (
            f'C11_FRESH_ENVELOPE_CASE {name}: expected refusal without output; '
            f'actual status={actual.returncode}, output_length={len(actual.stdout)}')
    no_command = attempt(seal(), ())
    assert (no_command.returncode, no_command.stdout) == (2, b'')
    print('C11_FRESH_EPOCH_NATIVE_ENVELOPE_TESTS_PASS_NOT_AUTHORIZED')


if __name__ == '__main__':
    main(str(Path(sys.argv[1]).resolve(strict=True)))
