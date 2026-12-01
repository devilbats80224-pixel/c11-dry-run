"""Verify approved historical simulation fill fixtures (never live accounts)."""
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]/'hosted_worker'/'fixtures'
PINS = {
    'oct-ideal': ('5698bd5fde7277d5e6b1b605cc752cb64308aafe0b76c1c69d7ec2224a1bcbd1',192,196),
    'oct-stress': ('d854d5121c2ab745727d0e486e57c7efbdf58d51a020171580cd0ae70939381b',192,196),
    'nov-ideal': ('03ee8a9b0d560fdd3fef34e36083c3c5f9f989ef25368da4e7dcc210dbf1b975',78,81),
    'nov-stress': ('e3dfad8d45f50a5b7d4f551ce17aee0cad6217f27ff28a5f8fd6c8ab51f1fc7b',78,81),
}
SCHEMA = {'E','col','execution_clock','fees','funding','net','price','qty','reason','side'}


def verify(case):
    pin,buys,sells=PINS[case]
    raw=(ROOT/('archive-paper-'+case+'.json')).read_bytes()
    actual=sha256(raw).hexdigest()
    assert actual==pin, ('C11_ARCHIVED_PAPER_FILL_SOURCE_HASH',case,'expected',pin,'actual',actual)
    rows=json.loads(raw,parse_float=Decimal)
    counts=Counter()
    # Per-symbol archive column is opaque; do not infer a symbol or non-fill
    # decision from the reference. A paper position can use multiple exits.
    remaining=defaultdict(Decimal)
    for i,r in enumerate(rows):
        assert set(r)==SCHEMA and r['side'] in ('BUY','SELL'), ('C11_ARCHIVED_PAPER_FILL_SCHEMA',case,i)
        side,col,qty=r['side'],r['col'],r['qty']
        assert qty>0 and r['price']>0 and r['fees']>=0
        qty=Decimal(qty)
        counts[side]+=1
        remaining[col]+=qty if side=='BUY' else -qty
        assert remaining[col]>=0, ('C11_ARCHIVED_PAPER_FILL_NEGATIVE_POSITION',case,i)
    assert (counts['BUY'],counts['SELL'])==(buys,sells), ('C11_ARCHIVED_FILL_COUNT',case,counts)
    assert sum(x>0 for x in remaining.values())==int(case.startswith('oct-'))
    return len(rows)


if __name__=='__main__':
    print({case:verify(case) for case in PINS})
