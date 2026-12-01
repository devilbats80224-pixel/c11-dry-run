"""Check the precise quote-aware projection/pre-roll edges, no mock decisions."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
from decimal import Decimal

from causal_bars import CausalBars, MINUTE, FIVE, QUARTER
from nov_sixteen_day_native_primary import NativeConsumer, DerivedMarket

AIOT_PIN='677f2ce71bf27c9332b375e44472b8ecc6ef3ee5c24ae6f1067e51bd56d90206'
S='AIOTUSDT'
E=1793462400000


def refused(fn,reason):
    try: fn()
    except ValueError as e: assert str(e)=='C11_NOV16_PRIMARY_'+reason,str(e)
    else: raise AssertionError('NEGATIVE_NOT_REFUSED')


def check(p):
    data=p.read_bytes()
    assert sha256(data).hexdigest()==AIOT_PIN
    rows=json.loads(gzip.decompress(data))['rows']
    db=CausalBars(':memory:')
    try:
        # A zero-roster close must still advance a pre-existing symbol. No
        # strategy function is present in this test, so it cannot report a call.
        c=NativeConsumer(db,None,None,None,None)
        for row in rows[:-5]:
            c.minute(S,row,preroll=row[1]<E-FIVE)
        c.close(E-FIVE,{})
        r=c.markets[S]
        assert r.rpd_cursor==E-FIVE and r.begun
        assert not db.range(S,MINUTE,E-MINUTE,E,E-FIVE)
        assert not db.range(S,QUARTER,E-QUARTER,E,E-FIVE)
        refused(lambda:c.minute(S,rows[-7],preroll=False),'BACKDATED_MARKET_TICK')
        for row in rows[-5:]:c.minute(S,row,preroll=False)
        c.close(E,{})
        q,=db.range(S,QUARTER,E-QUARTER,E,E)
        f=db.range(S,FIVE,E-QUARTER,E,E)
        assert len(f)==3 and r.rpd_cursor==E and c.count['actual_callbacks']==0
        expected=sum((Decimal(str(row[-1])) for row in rows[-15:]),Decimal(0))
        assert abs(Decimal(str(q.quote))-expected)<Decimal('1e-9')
    finally:
        db.db.close()
    db=CausalBars(':memory:')
    try:
        r=DerivedMarket(db,S,E-QUARTER)
        # No source rows for earlier minutes. The starter cannot infer them.
        assert r.project(E) is None
        assert r.estimate_reason=='MODEL_SOURCE_DERIVED_WIDE_CONTINUITY_GAP'
    finally:
        db.db.close()
    print('C11_NOV16_NATIVE_DERIVED_CAUSAL_OFF_ROSTER_EDGE_PASS')

if __name__=='__main__':
    import sys
    check(Path(sys.argv[1]))
