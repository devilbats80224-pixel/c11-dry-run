"""Independently verify exact route trace admission scope from frozen source inputs."""
import gzip,json
from hashlib import sha256,file_digest
from pathlib import Path
from collections import Counter
import sys

AUTH='MODELED_ORIGINAL_ROSTER_NO_OPENMARKET_RECEIPT'
ROUTES={'c11_nw5','c11_supplement'}
ISSUE={'AMBIGUOUS_ORIGINAL_RAW_POINT','MISSING_ORIGINAL_RAW_POINT'}
OFFER={'ANALYTICAL_NW5_KEEP','ANALYTICAL_NW5_VETO','ANALYTICAL_SWEEP_OFFER'}


def readback(source,oi,trace,part):
    assert 0<=part<8
    expected={}
    for day in range(1,17):
        with gzip.open(source/f'day{day:02d}/prototype.jsonl.gz','rt') as f:
            next(f)
            for _ in range(288):
                r=json.loads(next(f))
                for s in r['modeled_oi']:
                    if int.from_bytes(sha256(s.encode('utf-8')).digest()[:8],'big')%8==part:
                        k=r['close_clock'],s
                        assert k not in expected
                        expected[k]=None
    public=json.loads((oi/'issues.json').read_bytes())
    for e,s,r,t in public['issues']:
        if (e,s) in expected:
            assert expected[e,s] is None and r in ISSUE and t<e
            expected[e,s]=(r,t)
    seen=set(); c=Counter()
    with trace.open() as f:
        for line in f:
            row=json.loads(line)
            e,s,n=row['bar_E'],row['symbol'],row['route']
            k=e,s
            assert n in ROUTES and k in expected and (k,n) not in seen
            seen.add((k,n))
            assert row['source_basis']==AUTH and row['actual_production_offer'] is False
            assert row['historical_rank_receipt'] is False
            out=row['outcome']
            if expected[k] is not None:
                reason,first=expected[k]
                assert (out,row['reason'],row['first_unproved_oi_close'])==('UNAVAILABLE',reason,first)
                assert row.get('modeled_offer') is None
            elif out=='UNAVAILABLE':
                assert row['reason']=='ANALYTICAL_5M_OR_RPD_HISTORY_NOT_READY'
            if out in OFFER:
                v=row['modeled_offer'];assert v['symbol']==s and v['end']==e
                if n=='c11_nw5':
                    assert v['spell_start']==row['episode_start'] and v['keep']==(out=='ANALYTICAL_NW5_KEEP')
                else:
                    assert out=='ANALYTICAL_SWEEP_OFFER' and v['episode_start']==row['episode_start']
            else:
                assert row.get('modeled_offer') is None
            c[n,row.get('reason',out)]+=1
    assert seen=={(k,n) for k in expected for n in ROUTES}
    with trace.open('rb') as f:d=file_digest(f,'sha256').hexdigest()
    print('C11_NOV16_MODELED_ROUTE_TRACE_VERIFIED',json.dumps(dict(partition=part,
          keys=len(expected),rows=len(seen),results=[(*k,n) for k,n in sorted(c.items())],
          trace_sha256=d),ensure_ascii=False,sort_keys=True))


if __name__=='__main__':
    readback(*map(Path,sys.argv[1:4]),int(sys.argv[4]))
