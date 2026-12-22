"""Bind exact-package November modeled replay completion independently per part."""
import json
import re
import sys
from pathlib import Path


MARKER = 'C11_NOV16_MODELED_ROUTE_TRACE_VERIFIED '
PARTS = frozenset(range(8))


def need(ok, code):
    if not ok:
        raise ValueError(code)


def receipt(log, exact, part):
    need(bool(re.fullmatch('[0-9a-f]{40}', exact)) and type(part) is int and part in PARTS,
         'C11_FRESH_MODELED_SCOPE')
    rows = [line[len(MARKER):] for line in log.splitlines() if line.startswith(MARKER)]
    need(len(rows)==1, 'C11_FRESH_MODELED_READBACK_MISSING')
    row = json.loads(rows[0])
    need(type(row['partition']) is int and row['partition']==part and type(row['keys']) is int
         and row['keys']>0 and type(row['rows']) is int and row['rows']>0
         and bool(re.fullmatch('[0-9a-f]{64}', row['trace_sha256'])),
         'C11_FRESH_MODELED_READBACK_WRONG_PARTITION')
    return dict(exact=exact, partition=part, trace_sha256=row['trace_sha256'])


def verify(paths, exact):
    seen = set()
    for f in paths:
        row = json.loads(f.read_text())
        need(type(row) is dict and set(row)=={'exact','partition','trace_sha256'}
             and row['exact']==exact and type(row['partition']) is int
             and row['partition'] in PARTS and row['partition'] not in seen
             and f.name==f"modeled-{row['partition']}.json"
             and bool(re.fullmatch('[0-9a-f]{64}', row['trace_sha256'])),
             'C11_FRESH_MODELED_WRONG_OR_DUPLICATE_RECEIPT')
        seen.add(row['partition'])
    need(seen==PARTS and bool(re.fullmatch('[0-9a-f]{40}', exact)),
         'C11_FRESH_MODELED_REQUIRED_PARTITION_MISSING')


if __name__=='__main__':
    exact = sys.argv[2]
    if sys.argv[1]=='write':
        target = Path(sys.argv[4])
        target.mkdir(exist_ok=True)
        row = receipt(Path(sys.argv[3]).read_text(), exact, int(sys.argv[5]))
        (target / f"modeled-{row['partition']}.json").write_text(json.dumps(row)+'\n')
    elif sys.argv[1]=='verify':
        verify(Path(sys.argv[3]).glob('c11-fresh-modeled-*/*.json'), exact)
    else:
        raise SystemExit(64)
