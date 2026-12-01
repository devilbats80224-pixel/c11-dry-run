"""Byte-pinned sidecar seam and unknown classification proof, no strategy output."""
from collections import Counter
import gzip,json
from pathlib import Path

from nov_no_shift_oi_selector import DayOiSelector
from nov_sixteen_day_source_reader import manifest, START


def refused(fn,suffix):
    try:fn()
    except ValueError as e:
        assert str(e)=='C11_NOV_OI_SELECTOR_'+suffix,str(e)
    else:raise AssertionError('UNEXPECTED_ACCEPT')


def check(source,oi):
    c=DayOiSelector(oi)
    refused(lambda:c.advance(START+300000),'CLOCK_CONTINUITY')
    refused(lambda:DayOiSelector(oi,'0'*64),'UNREVIEWED_TOP_PIN')
    stats=Counter(); seams=0;marks={}
    for ref in manifest(source)['days']:
        with gzip.open(source/ref['relative_path'],'rt') as f:
            next(f)
            for i in range(288):
                obj=json.loads(next(f)); e=obj['close_clock']
                c.advance(e)
                if i==0 and e!=START: seams+=1
                for s,points in obj['modeled_oi'].items():
                    tape,onset,r,missing_at=c.tape(s,e,points)
                    assert e==tape.as_of and all(t+300000<=e for t in tape.values)
                    stats[r if r is not None else 'ONSET_VALIDATED']+=1
                    if e==START and s in ('AIOTUSDT','LSKUSDT','GWEIUSDT'):
                        marks[s]=(onset,r,missing_at)
                if e==START:
                    key=obj['modeled_oi']['AIOTUSDT']; t,v,a,p=key
                    refused(lambda:c.tape('AIOTUSDT',e,[t,'0',a,p]),'ORIGINAL_ENDPOINT_DRIFT')
                    refused(lambda:c.advance(START),'CLOCK_CONTINUITY')
    assert marks=={'AIOTUSDT':(1793438100000,None,None),
                   'LSKUSDT':(None,'AMBIGUOUS_ORIGINAL_RAW_POINT',1793462100000),
                   'GWEIUSDT':(None,'MISSING_ORIGINAL_RAW_POINT',1793404800000)}
    assert stats=={'ONSET_VALIDATED':43511,'AMBIGUOUS_ORIGINAL_RAW_POINT':2066,'MISSING_ORIGINAL_RAW_POINT':283}
    assert seams==15 and c.loaded_days==16
    print('C11_NOV16_ORIGINAL_OI_SELECTOR_SEAMS_UNKNOWN',dict(stats),seams)

if __name__=='__main__':
    import sys
    check(*map(Path,sys.argv[1:]))
