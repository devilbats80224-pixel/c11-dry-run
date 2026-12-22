"""Bind exact-package November modeled replay completion independently per part."""
import json
import re
import sys
from pathlib import Path


MARKER = 'C11_NOV16_MODELED_ROUTE_TRACE_VERIFIED '
PARTS = frozenset(range(8))
LOG_RECEIPT = 'C11_FRESH_MODELED_RECEIPT_V1 '
SOURCE = 'eaf1da04a47e5c5bacaedd3139edf92d6596c5e343e20510ad3ced6709058156'
OI = 'ff32571e1e02867e1ebe5d0dec6f5b424621146d1b9154e6b156932dbf1eb42e'
IMAGE = re.compile(r'sha256:[a-f0-9]{64}')
VERSION = re.compile(r'[0-9a-f]{40}')
FIELDS = {'exact','partition','trace_sha256','image','attempt','source_pin','oi_pin'}


def need(ok, code):
    if not ok:
        raise ValueError(code)


def receipt(log, exact, part, image, attempt):
    need(bool(VERSION.fullmatch(exact)) and type(part) is int and part in PARTS
         and IMAGE.fullmatch(image) and type(attempt) is int and attempt>0,
         'C11_FRESH_MODELED_SCOPE')
    rows = [line[len(MARKER):] for line in log.splitlines() if line.startswith(MARKER)]
    need(len(rows)==1, 'C11_FRESH_MODELED_READBACK_MISSING')
    row = json.loads(rows[0])
    need(type(row['partition']) is int and row['partition']==part and type(row['keys']) is int
         and row['keys']>0 and type(row['rows']) is int and row['rows']>0
         and bool(re.fullmatch('[0-9a-f]{64}', row['trace_sha256'])),
         'C11_FRESH_MODELED_READBACK_WRONG_PARTITION')
    return dict(exact=exact, partition=part, trace_sha256=row['trace_sha256'],
                image=image, attempt=attempt, source_pin=SOURCE, oi_pin=OI)


def validate_row(row, exact, part, image, attempt):
    need(type(row) is dict and set(row)==FIELDS and row['exact']==exact
         and type(row['partition']) is int and row['partition']==part and part in PARTS
         and row['image']==image and IMAGE.fullmatch(image)
         and type(row['attempt']) is int and row['attempt']==attempt and attempt>0
         and row['source_pin']==SOURCE and row['oi_pin']==OI
         and bool(re.fullmatch('[0-9a-f]{64}', row['trace_sha256'])),
         'C11_FRESH_MODELED_WRONG_OR_DUPLICATE_RECEIPT')


def from_job_log(log, exact, part, image, attempt):
    rows = [line.split(LOG_RECEIPT,1)[1] for line in log.splitlines()
            if re.match(r'^\S+ '+LOG_RECEIPT,line)]
    need(len(rows)==1, 'C11_FRESH_MODELED_JOB_RECEIPT_MISSING')
    row = json.loads(rows[0])
    validate_row(row,exact,part,image,attempt)
    return row


def verify(paths, exact, attempt):
    seen = set()
    image = None
    for f in paths:
        row = json.loads(f.read_text())
        part = row['partition']
        if image is None:
            image = row['image']
        validate_row(row,exact,part,image,attempt)
        need(part not in seen and f.name==f'modeled-{part}.json',
             'C11_FRESH_MODELED_WRONG_OR_DUPLICATE_RECEIPT')
        seen.add(part)
    need(seen==PARTS and bool(VERSION.fullmatch(exact)),
         'C11_FRESH_MODELED_REQUIRED_PARTITION_MISSING')


if __name__=='__main__':
    exact = sys.argv[2]
    if sys.argv[1]=='write':
        target = Path(sys.argv[4])
        target.mkdir(exist_ok=True)
        row = receipt(Path(sys.argv[3]).read_text(), exact, int(sys.argv[5]), sys.argv[6], int(sys.argv[7]))
        body = json.dumps(row, sort_keys=True)
        (target / f"modeled-{row['partition']}.json").write_text(body+'\n')
        print(LOG_RECEIPT+body)
    elif sys.argv[1]=='verify':
        verify(Path(sys.argv[3]).glob('c11-fresh-modeled-*/*.json'), exact, int(sys.argv[4]))
    else:
        raise SystemExit(64)
