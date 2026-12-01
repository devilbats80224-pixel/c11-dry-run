"""Negative controls on the original bytes; no expected strategy decisions."""
from pathlib import Path
import gzip,json,sqlite3
from collections import Counter
from tempfile import TemporaryDirectory

from nov_sixteen_day_source_reader import Coverage, manifest, stage, START, partition_filter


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
    refused(lambda:partition_filter(8,8),'PARTITION_SCOPE')
    refused(lambda:partition_filter(0,0),'PARTITION_SCOPE')
    lanes=[partition_filter(i,8) for i in range(8)]
    stats=[Counter() for _ in lanes]
    seen=set()
    for entry in original['days']:
        with gzip.open(root/entry['relative_path'],'rt') as z:
            next(z)
            for _ in range(288):
                raw=json.loads(next(z));e=raw['close_clock']
                for s in raw['modeled_oi']:
                    which=[i for i,f in enumerate(lanes) if f(s)]
                    assert len(which)==1
                    assert (e,s) not in seen
                    seen.add((e,s))
                    stats[which[0]]['keys']+=1
                    stats[which[0]]['due']+=not bool(e%900000)
    assert len(seen)==45860 and sum(x['due'] for x in stats)==15305
    assert all(x['keys'] for x in stats)
    print('C11_NOV16_PARTITION_UNION',json.dumps(stats,separators=(',',':')))
    print('C11_NOV16_NEGATIVE_PIN_SCOPE_FUTURE_MISSING_TERMINAL')

if __name__=='__main__':
    import sys
    main(Path(sys.argv[1]))
