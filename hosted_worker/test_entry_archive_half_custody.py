"""Evaluate original sizing with complete, timely and coherent input."""
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from standalone_policy import archived_half

E=1796489100000
AS_OF=E+16412
S='SYNTHUSDT'
start=E-3*QUARTER

def case(kind, expected):
    bars=CausalBars(':memory:')
    source=(.024372,.024264,.024907) if kind in ('observed','consistent','missing-5m') else (.024200,.024264,.024907)
    def row(i,width,p,q,arrived):
        return ClosedBar(start+i*width,arrived,p,p,p,p,1.,q)
    for width in (MINUTE,FIVE,QUARTER):
        rows=[]
        for i in range(3*QUARTER//width):
            j=i*width//QUARTER
            if (width==MINUTE and kind=='missing-minute' and i==14) or (
                    width==FIVE and kind=='missing-5m' and i==4):
                continue
            p=source[j]+(.000001 if width==FIVE and i==5 and kind!='consistent' else 0.)
            received=AS_OF+1 if kind=='late-minute' and width==MINUTE and i==14 else start+(i+1)*width+4
            rows.append(row(i,width,p,float((3-j)*width//MINUTE),received))
        bars.record(S,width,tuple(rows))
    before=tuple(bars.db.iterdump())
    result=archived_half(bars,S,E,AS_OF,source[-1])
    assert result is expected,('C11_TRUSTED_ARCHIVE_HALF_TERMINAL_BASIS',kind,expected,result)
    assert tuple(bars.db.iterdump())==before,'C11_ARCHIVE_HALF_REWROTE_NATIVE_SOURCE'
    bars.db.close()

for kind,answer in (('observed',False),('consistent',False),('missing-5m',False),
                    ('increasing',True),('missing-minute',None),('late-minute',None)):
    case(kind,answer)
print('C11_ENTRY_ARCHIVE_HALF_PROVENANCE_RECOVERY_PASS')
