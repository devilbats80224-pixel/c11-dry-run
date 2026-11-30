"""Use only invented times, amounts, and decisions in public CI."""
from hashlib import sha256
from io import StringIO
import json

from check_historical_trace import compare

C='1'*40
D='2'*64

def event(t,k,**v):
    return dict(clock=t,symbol='FIXTURE',kind=k,sequence=0,values=v)

events=[
    event(60,'decision',verdict='NO',reason='FIXTURE_NO',route=None,size=None),
    event(120,'decision',verdict='BUY',reason='FIXTURE_BUY',route='fixture',size=3),
    event(120,'fill',side='buy',qty=3,price=9,fee=0,funding=0),
    event(120,'holding',qty=3,hard_stop=7,protection=None,pending=False),
    event(120,'order',side='buy',qty=3,order_type='market'),
    event(180,'close',reason='FIXTURE_CLOSE',qty=3,price=12,net=9),
]

def roster(keys):
    return json.dumps(dict(schema='c11-checkpoint-eligibility-v1',data_sha256=D,
                           settings_sha256='3'*64,start_ms=1,end_ms=181,eligible=keys)).encode()


KEYS=roster([[60,'FIXTURE'],[120,'FIXTURE']])


def match(want,got,eligible=KEYS):
    return compare(want,got,candidate=C,data=D,eligible=eligible,eligible_sha=sha256(eligible).hexdigest())


def trace(engine,event_rows=events,eligible=KEYS,**change):
    header=dict(schema='c11-historical-trace-v1',engine=engine,data_sha256=D,settings_sha256='3'*64,
                start_ms=1,end_ms=181,candidate_sha=C,clock_count=2,
                eligibility_sha256=sha256(eligible).hexdigest())
    header.update(change)
    return StringIO('\n'.join(json.dumps(x) for x in [header,*event_rows]))

def expect(marker,want,got,eligible=KEYS):
    try:
        match(want,got,eligible)
    except ValueError as e:
        detail=json.loads(str(e))
        assert detail['code']==marker,e
        return detail
    else:
        raise AssertionError(('C11_HISTORICAL_EXPECTED_RED',marker))

def exercise():
    ref=lambda:trace('approved-backtest')
    act=lambda **kw:trace('packaged-dry-run',**kw)
    assert match(ref(),act())['decision_clocks']==2
    changed=events[:]
    changed[3]=event(120,'holding',qty=2,hard_stop=7,protection=None,pending=False)
    assert expect('C11_HISTORICAL_FIRST_DIVERGENCE',ref(),act(event_rows=changed))['matching_rows']==3
    expect('C11_HISTORICAL_INPUT_DIVERGENCE',ref(),act(settings_sha256='4'*64))
    expect('C11_HISTORICAL_CANDIDATE_NOT_PINNED',ref(),act(candidate_sha='4'*40))
    expect('C11_HISTORICAL_FIRST_DIVERGENCE',ref(),act(event_rows=events[1:]))
    expect('C11_HISTORICAL_ORDER_OR_DUPLICATE_EVENT',ref(),act(event_rows=[events[0],*events]))
    expect('C11_HISTORICAL_ELIGIBLE_DECISION_COVERAGE',
           trace('approved-backtest',event_rows=[]),act(event_rows=[]))
    # Both trace exporters drop the same second contract, but another final
    # decision at that close survives; the old clock-only check passed.
    keys=roster([[60,'FIXTURE'],[60,'OTHER'],[120,'FIXTURE']])
    error=expect('C11_HISTORICAL_ELIGIBLE_DECISION_COVERAGE',
                 trace('approved-backtest',eligible=keys),act(eligible=keys),keys)
    assert error['first_missing']==[60,'OTHER'] and error['missing']==1
    expect('C11_HISTORICAL_ELIGIBILITY_NOT_PINNED',ref(),act(),keys)
    replay=events[:1]+[dict(events[0],sequence=1)]+events[1:]
    expect('C11_HISTORICAL_DUPLICATE_FINAL_DECISION',
           trace('approved-backtest',event_rows=replay),act(event_rows=replay))
    print('C11_HISTORICAL_COMPARATOR_SYNTHETIC_CONTROLS_PASS')
    from test_historical_public_inputs import exercise as verify_public_inputs
    verify_public_inputs()


if __name__=='__main__':
    exercise()
