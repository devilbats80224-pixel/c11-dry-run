"""Offline first-close comparison of normalized, independently sourced evidence.

This does not authenticate evidence, define source freshness policy, launch, or
grant authority. Caller supplies the already-reviewed source age limit.
"""
import re
from collections import Counter

QUARTER_MS=900_000


def require(condition, label):
    if not condition:
        raise ValueError('C11_FRESH_FIRST_CLOSE_'+label)


def check(*, genesis,writer,oi,expected_source,max_age_ms,now_ms,receipts):
    zeros=('trades','orders','held','pending','unconfirmed')
    volume=genesis.get('volume')
    digest=lambda v:type(v) is str and re.fullmatch('[a-f0-9]{64}',v)
    require(genesis.get('schema')=='FRESH_NATIVE_EMPTY_READONLY' and digest(volume)
            and genesis.get('dry_run') is True and type(genesis.get('wallet_usdt')) is int
            and genesis['wallet_usdt']==1000 and all(type(genesis.get(k)) is int and genesis[k]==0 for k in zeros),
            'GENESIS')
    require(writer.get('schema')=='C11_FRESH_FIRST_CLOSE_WRITER_V1' and writer.get('volume')==volume
            and type(writer.get('old')) is int and writer['old']==0
            and type(writer.get('new')) is int and writer['new']==1,'WRITER')
    start,end,seen,source_ms=(writer.get('start_ms'),oi.get('end_ms'),oi.get('observed_ms'),oi.get('source_ms'))
    require(all(type(v) is int for v in (start,end,seen,source_ms,max_age_ms,now_ms))
            and 0<start<end<=seen<=end+QUARTER_MS<=now_ms and end%QUARTER_MS==0
            and end-start<=QUARTER_MS,'EPOCH')
    require(digest(expected_source) and oi.get('source')==expected_source and oi.get('final') is True
            and max_age_ms>0 and 0<source_ms<=seen and seen-source_ms<=max_age_ms,'OI20')
    symbols=oi.get('qualified')
    require(type(symbols) is list and all(type(s) is str and re.fullmatch('[A-Z0-9]{1,19}USDT',s) for s in symbols)
            and len(symbols)==len(set(symbols)),'QUALIFIED')
    found=Counter()
    for r in receipts:
        clock=r.get('observed_ms')
        if (r.get('volume')==volume and type(r.get('end_ms')) is int and r['end_ms']==end
            and r.get('schema')=='c11-entry-verdict-v1' and r.get('status')=='ORIGINAL_NATIVE_CALLBACK'
            and r.get('phase')=='primary' and r.get('route')=='c11_primary'
            and type(clock) is int and end<=clock<=end+QUARTER_MS
            and r.get('symbol') in symbols):
            found[r['symbol']]+=1
    require(found==Counter(symbols),'ORIGINAL_COVERAGE')
    return tuple(sorted(found))
