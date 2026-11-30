"""Use only invented times, amounts, and decisions in public CI."""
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

def trace(engine,event_rows=events,**change):
    header=dict(schema='c11-historical-trace-v1',engine=engine,data_sha256=D,settings_sha256='3'*64,
                start_ms=1,end_ms=181,candidate_sha=C,clock_count=2)
    header.update(change)
    return StringIO('\n'.join(json.dumps(x) for x in [header,*event_rows]))

def expect(marker,want,got):
    try:
        compare(want,got,candidate=C,data=D)
    except ValueError as e:
        assert json.loads(str(e))['code']==marker,e
    else:
        raise AssertionError(('C11_HISTORICAL_EXPECTED_RED',marker))

def exercise():
    ref=lambda:trace('approved-backtest')
    act=lambda **kw:trace('packaged-dry-run',**kw)
    assert compare(ref(),act(),candidate=C,data=D)['decision_clocks']==2
    changed=events[:]
    changed[3]=event(120,'holding',qty=2,hard_stop=7,protection=None,pending=False)
    expect('C11_HISTORICAL_FIRST_DIVERGENCE',ref(),act(event_rows=changed))
    expect('C11_HISTORICAL_INPUT_DIVERGENCE',ref(),act(settings_sha256='4'*64))
    expect('C11_HISTORICAL_CANDIDATE_NOT_PINNED',ref(),act(candidate_sha='4'*40))
    expect('C11_HISTORICAL_FIRST_DIVERGENCE',ref(),act(event_rows=events[1:]))
    expect('C11_HISTORICAL_ORDER_OR_DUPLICATE_EVENT',ref(),act(event_rows=[events[0],*events]))
    expect('C11_HISTORICAL_EMPTY_OR_INCOMPLETE_COVERAGE',
           trace('approved-backtest',event_rows=[]),act(event_rows=[]))
    print('C11_HISTORICAL_COMPARATOR_SYNTHETIC_CONTROLS_PASS')


if __name__=='__main__':
    exercise()
