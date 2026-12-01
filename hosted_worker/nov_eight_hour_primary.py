"""Run the existing packaged chronological callback on the pinned November tape."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

import october_contiguous_primary as runner

START,STOP=1793462400000,1793491200000
SOURCE_PIN='71b5643143698888d471d476f531f328809f87507b9acfd7ade13b455f8748b6'
GZIP_PIN='c4ea37bd148ef4ce7bf2fbaf0a3e15efc7fcac572f4b5fb2e1aae98256e88d20'
RAW_PIN='75ec9f8e01a07aab7109b6b9a7710155e3ee8a49009e78a997a3fe75858ebf67'


def read_tape(tape):
    packed=tape.read_bytes()
    if len(packed)!=665022 or sha256(packed).hexdigest()!=GZIP_PIN:
        raise ValueError('C11_NOV_EIGHT_HOUR_GZIP_DIGEST')
    raw=gzip.decompress(packed)
    if len(raw)!=2065458 or sha256(raw).hexdigest()!=RAW_PIN:
        raise ValueError('C11_NOV_EIGHT_HOUR_RAW_DIGEST')
    data=json.loads(raw)
    clocks,markets=data['clocks'],data['markets']
    if not (data['schema']=='c11-nov-eight-hour-modeled-input-v1'
            and data['origin']=='BINANCE_USD_OI_MODEL_NOT_ORIGINAL_OPENMARKET_PAGE'
            and data['availability']=='CLOSED_ARCHIVES_NOT_ORIGINAL_NETWORK_RECEIPTS'
            and data['roster_pin']==SOURCE_PIN and data['range_ms']==[START,STOP]
            and [e for e,_ in clocks]==list(range(START,STOP,runner.FIVE))
            and all(s==sorted(set(s)) for _,s in clocks)
            and sum(len(s) for _,s in clocks)==1583
            and set(x for _,s in clocks for x in s)==markets.keys() and len(markets)==24):
        raise ValueError('C11_NOV_EIGHT_HOUR_CLOCK_SCOPE')
    if any(set(m)!= {'minute','five','quarter','oi','source','pins'} for m in markets.values()):
        raise ValueError('C11_NOV_EIGHT_HOUR_MARKET_SCOPE')
    return data


def run(tape,output):
    data=read_tape(tape)
    # Isolated test process only. The existing chronological runner has an
    # October-pinned intake, now replaced with the above verified NOV source.
    # Runtime, CausalBars, receipts and installed Freqtrade code are unchanged.
    with patch.multiple(runner, LO=START, STOP=STOP, input_at=lambda *_:data):
        runner.run(tape,None,output)
    with output.open() as fd:
        stat=json.loads(fd.readline())
    assert (stat['clock_start'],stat['clock_stop_exclusive'],stat['clocks'],
            stat['modeled_keys'],stat['symbols'],stat['orders'],stat['publisher_receipts'])==(
                START,STOP,96,1583,24,0,0)
    print('C11_NOV_EIGHT_HOUR_PACKAGED',json.dumps(stat,sort_keys=True),flush=True)


if __name__=='__main__':
    import sys
    run(*map(Path,sys.argv[1:]))
