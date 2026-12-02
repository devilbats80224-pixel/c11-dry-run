"""Granted history subset must persist only present candles and replan holes."""
from concurrent.futures import Future
import argparse
import asyncio
import socket
from types import SimpleNamespace as N

from causal_bars import CausalBars, ClosedBar, MINUTE as M, QUARTER as Q
from closed_minute_basis import project_closed_minutes
from native_primary_lane import NativePrimaryLane
from owner_child_protocol import frame, strict_line
from primary_only_route import SweepMinuteJob, sweep_missing_minute_ranges
from shared_history_forwarder import SharedHistoryForwarder
from shared_native_budget import SharedNativeBudget

E=1796077800000
G=120
S='OWNERUSDT'
NOW=E+117
LEFT=E-4*Q
RIGHT=LEFT+Q
LISTING=LEFT-Q
clock=lambda:NOW
witness=N(symbol=S,fact=N(symbol=S,generation=G,boundary=E,origin=LISTING),
          proof=N(open_ms=LEFT),deficit=(LEFT,RIGHT))

def candle(t):
    return [t,'2','3','1','2','4',t+M-1,'8',10,'0','0','0']

def exercise():
    store=CausalBars(':memory:')
    store.contract_segment=lambda *_:witness.proof
    core=N(protection_due=lambda:False,inflight={})
    owner=N(store=store,worker=N(freqtrade=N(config={'dry_run':True})),
            run=N(wall=clock,closed=False,queue=core),
            tap=N(current=lambda x:x is witness.fact),
            minute_admission=N(cycle_headroom=lambda:True))
    budget=SharedNativeBudget(clock)
    budget.set_scope(G,E)
    p,c=socket.socketpair()
    p.setblocking(False)
    c.settimeout(1)
    stream=c.makefile('rb')
    future=Future()
    future.set_result(p)
    forwarder=SharedHistoryForwarder(budget,clock,start=lambda:future)
    lane=NativePrimaryLane(owner,forwarder.lane)
    serial=0
    def offer(start,stop):
        nonlocal serial
        serial+=1
        job=SweepMinuteJob(S,G,E,LISTING,LEFT,LEFT,start,stop,f'{serial:032x}')
        assert lane.pending.offer(job,witness), f'C11_SWEEP_EXPECTED_GRANT_NOT_RESERVED {start}..{stop}'
        forwarder.pump()
        request=strict_line(stream.readline())
        tag=request['tag']
        c.sendall(frame({'ready':tag,'abi':3}))
        forwarder.pump()
        assert strict_line(stream.readline())['go']==tag
        return tag
    def reply(tag,rows,*,status=200,wire=NOW):
        c.sendall(frame(dict(tag=tag,status=status,used=1,rows=rows,received=NOW,wire_ms=wire)))
        lane.pending.drain(lane.complete)
    def refused(rows,*,wire=NOW):
        tag=offer(LEFT,RIGHT)
        reply(tag,rows,wire=wire)
        assert strict_line(stream.readline())=={'cancel':tag}
        assert not current()
    def current():
        return tuple(row[0] for row in store.db.execute(
            'SELECT open_ms FROM candle WHERE symbol=? AND width=? ORDER BY open_ms',(S,M)))
    try:
        original=tuple(range(LEFT,RIGHT,M))
        refused([])
        refused([candle(LEFT-M)])
        refused([candle(RIGHT)])
        refused([candle(LEFT+1)])
        refused([candle(LEFT+M),candle(LEFT)])
        refused([candle(LEFT),candle(LEFT)])
        invalid=candle(LEFT)
        invalid[1]='bad'
        refused([invalid,candle(LEFT+M)])
        refused([candle(LEFT)],wire=None)
        indices=(0,3,4,7,10,12,14)
        subset=tuple(original[i] for i in indices)
        reply(offer(LEFT,RIGHT),[candle(t) for t in subset])
        assert current()==subset, (
            f'C11_SWEEP_AUTHENTICATED_SUBSET_DROPPED step=persist expected={len(subset)} actual={len(current())}')
        assert not project_closed_minutes(store,S,Q,LEFT,RIGHT,NOW), 'C11_SWEEP_INCOMPLETE_QUARTER_PROJECTED'
        owed=set(original)-set(subset)
        pages=tuple(sweep_missing_minute_ranges(LEFT,RIGHT,current(),()))
        assert {t for a,b in pages for t in range(a,b,M)}==owed
        for a,b in pages:
            reply(offer(a,b),[candle(t) for t in range(a,b,M)])
        assert current()==original and project_closed_minutes(store,S,Q,LEFT,RIGHT,NOW)
        assert tuple(sweep_missing_minute_ranges(LEFT,RIGHT,current(),()))==()
        assert lane._typed_evidence=={} and not lane.recorded
        tag=offer(LEFT,RIGHT)
        reply(tag,[candle(LEFT)],status=429)
        assert strict_line(stream.readline())=={'cancel':tag}
        assert current()==original
        reopened=SweepMinuteJob(S,G,E,LISTING,LEFT,LEFT,LEFT,RIGHT,'f'*32)
        assert not lane.pending.offer(reopened,witness), 'C11_SWEEP_PROVIDER_429_NOT_HONORED'
        print('C11_SWEEP_VERIFIED_SUBSET_RETAINED_EXACT_REMAINDER_PROJECTED')
    finally:
        lane.close()
        forwarder.close()
        stream.close()
        c.close()
        store.db.close()

async def assert_child_subset_contract():
    from async_native_ccxt import SharedNativeAsync, context
    from admission_minute_job import MinuteHistoryJob
    from shared_history_child import decode_page

    j=SweepMinuteJob(S,G,E,LISTING,LEFT,LEFT,LEFT,RIGHT,'0'*32)
    descriptor=j.child()
    params=decode_page(descriptor)
    assert descriptor.get('sweep_subset') is True
    for index,flags in enumerate(({}, {'bootstrap':True}, {'exact_fragment':True})):
        left=E-50*Q if flags.get('bootstrap') else LEFT
        right=left+Q
        ordinary=MinuteHistoryJob(S,G,E,LISTING if not flags.get('bootstrap') else E-1000*Q,
                                  f'{index:032x}',left,right,**flags)
        if not flags.get('bootstrap'):
            wire=decode_page(ordinary.child())
            assert wire==params
        assert ordinary.child().get('sweep_subset') is True
    assert params==dict(symbol=S,interval='1m',startTime=LEFT,endTime=RIGHT-1,limit=15)
    rows=[candle(LEFT+2*M),candle(RIGHT-M)]

    async def fake_provider(query):
        assert query==params
        t=context.get()
        assert t.before_wire()
        t.entered=True
        t.sent=E
        t.status=200
        t.weight=1
        return rows

    client=SharedNativeAsync.__new__(SharedNativeAsync)
    client.exchange=N(fapiPublicGetKlines=fake_provider)
    _,exact=await client.page(params,lambda:True,bootstrap=True)
    _,allowed=await client.page(params,lambda:True,bootstrap=True,sweep_subset=True)
    assert exact==() and allowed==tuple(rows), 'C11_SWEEP_CHILD_DROPPED_VALID_SUBSET'
    rows.append(candle(RIGHT))
    _,invalid=await client.page(params,lambda:True,bootstrap=True,sweep_subset=True)
    assert invalid==(), 'C11_SWEEP_CHILD_ACCEPTED_FOREIGN_MINUTE'


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--owner-only',action='store_true')
    args=parser.parse_args()
    exercise()
    if not args.owner_only:
        asyncio.run(assert_child_subset_contract())
        print('C11_SWEEP_CHILD_DISPATCH_CONTRACT_PASS')
