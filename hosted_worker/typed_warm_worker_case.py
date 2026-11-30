"""No-network, exact archived raw candles; observed scheduling condition is modeled."""
from concurrent.futures import Future
from contextlib import asynccontextmanager
from threading import Thread
from urllib.parse import urlsplit, parse_qs
import asyncio
import json
import socket
import time

from multidict import CIMultiDict
from freqtrade.persistence import Trade

from causal_bars import ClosedBar, FIVE, MINUTE, QUARTER
import shared_history_child


def run_case(worker, policy, run, wire, receipts, clock, end, pair, advice, exact_requests,
             reset_process_cycle):
    symbol='STBLUSDT'
    bars=policy.bars
    offers=[]
    typed_requests=[]
    peers=[]
    receipts={row['timeframe']:row for row in receipts}
    clock[0]=end+2_000
    start=end-QUARTER
    for width,tf in ((FIVE,'5m'),(QUARTER,'15m')):
        tape=receipts[tf]
        assert tape['receive_ms']<=clock[0], 'C11_TYPED_WARM_ARCHIVE_CLOCK'
        # Read only prior rows. The current quarter comes solely from the
        # later shared child, never from matched SQL or a direct wide row.
        prefix=tuple(ClosedBar(raw[0],tape['receive_ms'],*(float(raw[k]) for k in (1,2,3,4,5,7)))
                     for raw in tape['raw_kline_rows'] if raw[0]<start)
        bars.record(symbol,width,prefix)
    raw=tuple(row for row in receipts['1m']['raw_kline_rows'] if start<=row[0]<end)
    assert tuple(row[0] for row in raw)==tuple(range(start,end,MINUTE)), 'C11_TYPED_WARM_TERMINAL_TAPE_GRID'
    assert all(not bars.range(symbol,width,start,end,clock[0]) for width in (MINUTE,FIVE,QUARTER))

    class FixtureResponse:
        def __init__(self,url,rows=raw):
            self.url=url; self.history=(); self.status=200; self.reason='OK'; self.content=self
            self.headers=CIMultiDict({'x-mbx-used-weight-1m':'12','Content-Type':'application/json'})
            self.body=json.dumps(rows).encode(); self.content_length=len(self.body)
        async def iter_chunked(self,_):
            yield self.body
        async def text(self,errors='replace'):
            return self.body.decode(errors)

    class FixtureSession:
        closed=False
        @asynccontextmanager
        async def get(self,url,allow_redirects,**kw):
            # Only the intercepted physical HTTP request is synthetic. The
            # confined shared child validates unsigned URL/shape & GO first.
            u=urlsplit(str(url))
            fields=parse_qs(u.query)
            target=dict(symbol=[symbol],interval=['1m'],startTime=[str(start)],
                        endTime=[str(end-1)],limit=['15'])
            if fields!=target:
                # Unrelated candidates are not part of the tape; report empty
                # official rows honestly without claiming a uniform market.
                yield FixtureResponse(url,())
                return
            assert allow_redirects is False and (u.scheme,u.netloc,u.path)==(
                'https','fapi.binance.com','/fapi/v1/klines'), 'C11_TYPED_WARM_WIRE_SCOPE'
            assert receipts['1m']['receive_ms']<=clock[0], 'C11_TYPED_WARM_ARCHIVE_CAUSALITY'
            typed_requests.append((clock[0],dict(fields)))
            yield FixtureResponse(url)

    def start_peer():
        p,c=socket.socketpair()
        p.setblocking(False);c.setblocking(False)
        def serve():
            with c:
                try:
                    asyncio.run(shared_history_child.serve(c,3,FixtureSession()))
                except ConnectionResetError:
                    pass
        thread=Thread(target=serve,name='offline-typed-warm-tape',daemon=True)
        thread.start()
        peers.append(thread)
        future=Future()
        future.set_result(p)
        return future

    wire.start=start_peer
    original_trace=wire.trace
    def trace(event):
        if event.get('symbol')==symbol and (event.get('page_start_ms'),event.get('page_end_ms'))==(start,end):
            offers.append(event)
        if original_trace is not None:original_trace(event)
    wire.trace=trace

    # Raise only the existing local counter under a credible, current public
    # header. This synthetic load models the denial but neither overrides the
    # live guard nor reserves any extra capacity for the typed job.
    budget=run.queue.limiter
    budget.note_authoritative_ip_header(clock[0],12,2400)
    for _ in range(96):budget.account_incumbent_before_wire(1)
    initial=len(exact_requests)
    initial_trace=len(advice)
    committed=[]
    for i in range(12):
        reset_process_cycle()
        worker.freqtrade.process()
        bars_now=tuple(bars.range(symbol,MINUTE,start,end,clock[0]))
        if len(bars_now)==15 and not committed:
            assert [r.close for r in bars_now]==[float(r[4]) for r in raw], 'C11_TYPED_WARM_EXACT_CURRENT_BARS'
            committed.extend(bars_now)
        # Give the actual offline IPC child scheduling time, not permission
        # to cross a future source generation or close.
        time.sleep(.015)
        clock[0]+=500
    wire.close()
    for thread in peers:thread.join(.25)
    assert not any(thread.is_alive() for thread in peers),'C11_TYPED_WARM_CHILD_NOT_JOINED'
    stage={x.get('stage') for x in offers}
    print('C11_TYPED_WARM_WORKER_STAGE',len(typed_requests),len(committed),len(stage),
          int((symbol,end) in run._terminal_data_admitted),flush=True)
    assert (len(typed_requests),len(committed))==(1,15) and {
        'RESERVED','GRANT_WRITTEN','REPLY_ACCEPTED','PERSISTED'}<=stage, (
            'C11_TYPED_WARM_NO_EXACT_DATA_RECEIPT',len(typed_requests),len(committed),
            {x.get('stage_reason') for x in offers}, {x.get('reason') for x in offers})
    assert run._original_history_end==end and (symbol,end) in run._terminal_data_admitted and (
        symbol,end) not in run._original_public_admitted, 'C11_TYPED_WARM_DID_NOT_CROSS_ORIGINAL_WIRE'
    actual=tuple(e for e in advice[initial_trace:] if e[1:]==(pair,'ORIGINAL_NATIVE_CALLBACK'))
    print('C11_TYPED_WARM_WORKER_COUNTS',len(typed_requests),len(committed),len(actual),
          len(exact_requests)-initial,flush=True)
    assert len(actual)==1 and (pair,end) in run.warm.claimed, 'C11_TYPED_WARM_ROWS_DO_NOT_REACH_NATIVE_CALLBACK'
    assert not Trade.get_trades().all(), 'C11_TYPED_WARM_UNEXPECTED_ORDER'
    print('C11_PACKAGED_TYPED_TERMINAL_ORIGINAL_WARM_CALLBACK_ONCE',flush=True)
