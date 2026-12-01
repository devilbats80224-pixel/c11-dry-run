"""Negative controls on the original bytes; no expected strategy decisions."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from nov_sixteen_day_source_reader import Coverage, manifest, stage, START


def refused(f, reason):
    try:
        f()
    except ValueError as e:
        assert str(e)=='C11_NOV16_'+reason,str(e)
    else:
        raise AssertionError('C11_NOV16_NEGATIVE_ACCEPTED_'+reason)


def main(root):
    original=manifest(root)
    with TemporaryDirectory() as path:
        forged=Path(path)
        (forged/'manifest.json').write_bytes(b'{}')
        refused(lambda:manifest(forged),'MANIFEST_DIGEST')
        db=sqlite3.connect(':memory:')
        try:
            entry=original['days'][0]
            refused(lambda:stage(root,dict(entry,gzip_sha256='0'*64),0,db),'SHARD_GZIP_DIGEST')
            refused(lambda:stage(root,dict(entry,relative_path='../escape'),0,db),'SHARD_SCOPE')
        finally:
            db.close()
    c=Coverage()
    c.observed['AIOTUSDT']=START+60000
    refused(lambda:c.close(START,{}),'LOOKAHEAD')
    c.observed.clear()
    refused(lambda:c.close(START,{'AIOTUSDT':[]}), 'CANDIDATE_TERMINAL_MISSING')
    print('C11_NOV16_NEGATIVE_PIN_SCOPE_FUTURE_MISSING_TERMINAL')

if __name__=='__main__':
    import sys
    main(Path(sys.argv[1]))
