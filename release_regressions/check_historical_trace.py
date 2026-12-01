"""Compare two independent, ordered C11 lifecycle outputs.

Only the comparison tool is public. Historical input files and both traces
belong to a separate, authorized private invocation.
"""
from argparse import ArgumentParser
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from itertools import zip_longest
from pathlib import Path
import json
import re

HASH = re.compile(r'[0-9a-f]{64}\Z')
SOURCE = re.compile(r'[0-9a-f]{40}\Z')
KIND = {'decision', 'order', 'fill', 'holding', 'close'}
HEADER = {'schema','engine','data_sha256','settings_sha256','start_ms','end_ms','candidate_sha','clock_count','eligibility_sha256'}
PAYLOAD = {
    'decision': {'verdict','reason','route','size'},
    'order': {'side','qty','order_type'},
    'fill': {'side','qty','price','fee','funding'},
    'holding': {'qty','hard_stop','protection','pending'},
    'close': {'reason','qty','price','net'},
}


def fail(code, **detail):
    raise ValueError(json.dumps(dict(code=code,**detail),default=str,sort_keys=True))


def valid_venue_symbol(value):
    # Compare original code points. Do not case-fold, normalize, or trim.
    # The native venue token is a bounded Unicode alphanumeric identifier.
    return type(value) is str and 1 <= len(value) <= 100 and value.isalnum()


def read_header(line, engine):
    if not line:
        fail('C11_HISTORICAL_EMPTY_TRACE',engine=engine)
    d = json.loads(line,parse_float=Decimal)
    if (set(d)!=HEADER or d['schema']!='c11-historical-trace-v1' or d['engine']!=engine
            or not all(type(d[k]) is str and HASH.fullmatch(d[k])
                       for k in ('data_sha256','settings_sha256','eligibility_sha256'))
            or not SOURCE.fullmatch(d['candidate_sha'] or '')
            or not all(type(d[k]) is int for k in ('start_ms','end_ms','clock_count'))
            or not 0<d['start_ms']<d['end_ms'] or d['clock_count']<=0):
        fail('C11_HISTORICAL_INVALID_HEADER',engine=engine)
    return d


def rows(fp, header):
    previous = None
    for i,line in enumerate(fp,2):
        d = json.loads(line,parse_float=Decimal)
        if set(d)!= {'clock','symbol','kind','sequence','values'}:
            fail('C11_HISTORICAL_INVALID_ROW',engine=header['engine'],row=i)
        clock,symbol,kind,n = d['clock'],d['symbol'],d['kind'],d['sequence']
        if (type(clock) is not int or not header['start_ms']<=clock<header['end_ms']
                or not valid_venue_symbol(symbol)
                or kind not in KIND or type(n) is not int or n<0
                or type(d['values']) is not dict or set(d['values'])!=PAYLOAD[kind]):
            fail('C11_HISTORICAL_INVALID_EVENT',engine=header['engine'],row=i)
        key = clock,symbol,kind,n
        if previous is not None and key<=previous:
            fail('C11_HISTORICAL_ORDER_OR_DUPLICATE_EVENT',engine=header['engine'],row=i,event=key)
        previous = key
        yield key,d['values']


def read_eligibility(raw, expected, header):
    actual = sha256(raw).hexdigest()
    if actual!=expected or header['eligibility_sha256']!=expected:
        fail('C11_HISTORICAL_ELIGIBILITY_NOT_PINNED',expected=expected,actual=actual,
             trace=header['eligibility_sha256'])
    obj=json.loads(raw)
    if (type(obj) is not dict
            or set(obj)!={'schema','data_sha256','settings_sha256','start_ms','end_ms','eligible'}
            or obj['schema']!='c11-checkpoint-eligibility-v1'
            or any(obj[k]!=header[k] for k in ('data_sha256','settings_sha256','start_ms','end_ms'))
            or type(obj['eligible']) is not list):
        fail('C11_HISTORICAL_ELIGIBILITY_SCOPE')
    out=set()
    last=None
    for i,row in enumerate(obj['eligible']):
        if (type(row) is not list or len(row)!=2 or type(row[0]) is not int
                or not header['start_ms']<=row[0]<header['end_ms']
                or not valid_venue_symbol(row[1])):
            fail('C11_HISTORICAL_INVALID_ELIGIBILITY_KEY',row=i+1)
        key=tuple(row)
        if last is not None and key<=last:
            fail('C11_HISTORICAL_ORDER_OR_DUPLICATE_ELIGIBILITY',event=key,row=i+1)
        out.add(key)
        last=key
    if len({clock for clock,_ in out})!=header['clock_count']:
        fail('C11_HISTORICAL_ELIGIBILITY_CLOCK_COUNT')
    return out


def compare(expected, actual, *, candidate, data, eligible, eligible_sha):
    if not SOURCE.fullmatch(candidate) or not HASH.fullmatch(data) or not HASH.fullmatch(eligible_sha):
        fail('C11_HISTORICAL_EXPECTED_PIN_INVALID')
    ref = read_header(expected.readline(),'approved-backtest')
    got = read_header(actual.readline(),'packaged-dry-run')
    if got['candidate_sha']!=candidate:
        fail('C11_HISTORICAL_CANDIDATE_NOT_PINNED',expected=candidate,actual=got['candidate_sha'])
    for key in ('data_sha256','settings_sha256','start_ms','end_ms','clock_count','eligibility_sha256'):
        if ref[key]!=got[key]:
            fail('C11_HISTORICAL_INPUT_DIVERGENCE',field=key,expected=ref[key],actual=got[key])
    if ref['data_sha256']!=data:
        fail('C11_HISTORICAL_DATA_NOT_PINNED',expected=data,actual=ref['data_sha256'])
    wanted=read_eligibility(eligible,eligible_sha,ref)
    tally=Counter()
    decisions=set()
    matching_rows=0
    for want,seen in zip_longest(rows(expected,ref),rows(actual,got)):
        if want!=seen:
            fail('C11_HISTORICAL_FIRST_DIVERGENCE',expected=want,actual=seen,matching_rows=matching_rows)
        event,values=want
        matching_rows+=1
        tally[event[2]]+=1
        if event[2]=='decision':
            key=event[:2]
            if key in decisions:
                fail('C11_HISTORICAL_DUPLICATE_FINAL_DECISION',event=key)
            decisions.add(key)
            tally['decision:'+str(values['verdict'])]+=1
    if decisions!=wanted:
        missing=wanted-decisions
        unexpected=decisions-wanted
        fail('C11_HISTORICAL_ELIGIBLE_DECISION_COVERAGE',missing=len(missing),unexpected=len(unexpected),
             first_missing=min(missing,default=None),first_unexpected=min(unexpected,default=None))
    if not all(tally[k] for k in KIND):
        fail('C11_HISTORICAL_EMPTY_OR_INCOMPLETE_COVERAGE',matched=dict(tally))
    return dict(status='C11_HISTORICAL_TRACES_MATCH',matched=dict(tally),matching_rows=matching_rows,
                decision_clocks=ref['clock_count'],eligible_decisions=len(decisions))


def main():
    ap=ArgumentParser()
    ap.add_argument('expected',type=Path)
    ap.add_argument('actual',type=Path)
    ap.add_argument('--candidate',required=True)
    ap.add_argument('--data',required=True)
    ap.add_argument('--eligibility',type=Path,required=True)
    ap.add_argument('--eligibility-sha',required=True)
    args=ap.parse_args()
    try:
        with args.expected.open() as exp,args.actual.open() as act:
            print(json.dumps(compare(exp,act,candidate=args.candidate,data=args.data,
                                     eligible=args.eligibility.read_bytes(),eligible_sha=args.eligibility_sha),sort_keys=True))
    except (ValueError,OSError) as e:
        # A real private job captures exact diagnostics only in that private run.
        print(e)
        raise SystemExit(1) from None


if __name__=='__main__':
    main()
