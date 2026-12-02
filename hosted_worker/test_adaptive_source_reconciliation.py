"""Audit the integration inventory; actual behavior still requires packaged tests."""
from pathlib import Path
import json,re,subprocess,sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
data=json.loads((HERE/'adaptive_source_reconciliation.json').read_text())
rows=data['source_reconciliation']
assert data['schema']==1
assert [r['pull'] for r in rows]==[*range(152,160),*range(161,169)]
assert len({r['sha'] for r in rows})==len({r['test'] for r in rows})==16
record=(ROOT/'docs/version-records/adaptive-market-minute-transport-and-owner-handoff.md').read_text()
assert data['integration_base'] in record
shell=(HERE/'run-github-replay.sh').read_text()
tests=re.search(r'(?m)^    for test_name in (.+); do$',shell)
assert tests, 'C11_MISSING_EXACT_PACKAGED_REGRESSION_DRIVER'
tests=tests.group(1).split()
for r in rows:
    key=r['pull']
    assert re.fullmatch('[a-f0-9]{40}',r['sha']) and r['sha'] in record,key
    assert r['marker'] in (ROOT/r['source']).read_text(),(key,r['source'])
    assert (ROOT/r['test']).is_file() and tests.count(Path(r['test']).name)==1,(key,r['test'])
    # These exact sources are inherited by local merges (old individually
    # verified sources were ported as code, so use runtime fixtures for them).
    if key>=165 and "--verify-stack" in sys.argv:
        result=subprocess.run(['git','merge-base','--is-ancestor',r['sha'],'HEAD'],cwd=ROOT)
        assert result.returncode==0, (key,'C11_STACK_NOT_INTEGRATED')
print('C11_ADAPTIVE_16_SOURCES_AND_16_PACKAGED_REGRESSIONS_REGISTERED')
