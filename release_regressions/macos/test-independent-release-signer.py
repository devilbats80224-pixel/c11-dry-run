"""Run the compiled signer through its validation-only input and refusal paths."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def canonical(d):
    return json.dumps(d, sort_keys=True, separators=(',', ':')).encode()


def main(binary):
    pin = '046b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c2964fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5'
    bindings={k:'a'*64 for k in ('policy_digest','ledger_digest','scope_digest','candidate_runtime',
                                 'catalog_digest','ci_evidence','backup_evidence')}
    bindings.update({k:'sha256:'+'b'*64 for k in ('parent_image','rollback_image','candidate_base_image')})
    bindings['policy_revision']=1
    ticket=dict(bindings,schema='C11_PAPER_STANDING_RELEASE_V1',operation='paper_only_cutover',
                issuer=hashlib.sha256(bytes.fromhex(pin)).hexdigest(), issued_ms=999,expires_ms=2000,
                owner_policy_since_ms=10,finish_checks_ms=20,nonce='d'*64)
    def call(body):
        return subprocess.run([binary, '--validate-test-envelope'],input=body,capture_output=True,check=False)
    def packet(t=ticket, e=bindings, p=pin):
        return canonical(dict(schema='C11_PROTECTED_INDEPENDENT_ISSUANCE_V1',release_pin=p,
                              expected=e,ticket_hex=canonical(t).hex()))
    good=call(packet())
    assert good.returncode==0 and good.stdout==b'C11_NATIVE_INDEPENDENT_RELEASE_ENVELOPE_PASS_NOT_SIGNED\n'
    for bad in [packet(dict(ticket,expires_ms=1000)),packet(dict(ticket,issued_ms=1001)),
                packet(dict(ticket,operation='live_trade')),packet(dict(ticket,issuer='f'*64)),
                packet(dict(ticket,ci_evidence='f'*64)),packet(dict(ticket,policy_revision=True)),
                packet(e=dict(bindings,rollback_image='sha256:'+'d'*64)),
                packet(p='04'+'f'*128),b'x'*8193,packet()+b'\n']:
        result=call(bad)
        assert result.returncode==2 and not result.stdout and b'C11_INDEPENDENT_RELEASE_SIGNER_REFUSED' in result.stderr
    denied = subprocess.run([binary, 'arbitrary-key-or-path'], input=packet(),capture_output=True,check=False)
    assert denied.returncode==2 and not denied.stdout and not re.search(rb'[0-9a-f]{128}',denied.stderr)
    print('C11_INDEPENDENT_NATIVE_SIGNING_INPUT_TESTS_PASS')


if __name__=='__main__':
    main(str(Path(sys.argv[1]).resolve(strict=True)))
