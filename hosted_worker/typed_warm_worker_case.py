"""No-network, exact archived raw candles; observed scheduling condition is modeled."""
from concurrent.futures import Future
from contextlib import asynccontextmanager
from threading import Thread, get_ident
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, parse_qs
import asyncio
import json
import socket
import time
from unittest.mock import patch
import native_entry_owner

from multidict import CIMultiDict
from freqtrade.persistence import Trade

from causal_bars import ClosedBar, FIVE, MINUTE, QUARTER
from entry_verdict_receipt import ACTIVE
from native_entry_owner import exact_frame_end
import shared_history_child


def run_case(worker, policy, run, outer, receipts, clock, end, pair, advice, exact_requests,
             reset_process_cycle):
    symbol='STBLUSDT'
    bars=policy.bars
    offers=[]
    history_gate=[]
    typed_requests=[]
    peers=[]
    peer_errors=[]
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
            return self.body.decode(errors=errors)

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
        async def launch():
            loop=asyncio.get_running_loop()
            loop.set_exception_handler(lambda _loop,ctx:peer_errors.append(
                type(ctx['exception']).__name__ if 'exception' in ctx else 'MissingException'))
            await shared_history_child.serve(c,3,FixtureSession())
        def serve():
            with c:
                try:
                    asyncio.run(launch())
                except ConnectionResetError:
                    pass
                except (OSError,ValueError,TypeError,AttributeError) as e:
                    peer_errors.append(type(e).__name__)
        thread=Thread(target=serve,name='offline-typed-warm-tape',daemon=True)
        thread.start()
        peers.append(thread)
        future=Future()
        future.set_result(p)
        return future

    # Reuse the sealed native history scheduler with the same fixture-only
    # attachment used in replay_jct_worker.py: the guarded release itself
    # stays disabled. The replacement does not synthesize market authority.
    from atr_er_checkpoint import AtrErCheckpoint
    from cold_prefix import ColdPrefixAdmission
    from current_history import CurrentHistory
    from native_minute_admission_loop import MinuteAdmissionLoop
    from native_primary_lane import NativePrimaryLane
    from prepared_owner_history import BoundOwnerHistory
    from shared_history_forwarder import SharedHistoryForwarder
    existing=run.isolated_history
    existing.close()
    h=BoundOwnerHistory.__new__(BoundOwnerHistory)
    h.worker=run.worker
    h.run=run
    h.owner=get_ident()
    h.tap=CurrentHistory(run.worker.freqtrade,run.wall,run.plan.mono,())
    h.store=bars
    h.atr=AtrErCheckpoint(bars)
    h.facts=()
    h.pending=h.last_background=h.archive_prep=h.opg_recovery=None
    h.history_sink=None
    h.cold_prefix=ColdPrefixAdmission({},run.wall)
    h.io=SimpleNamespace(spawn=None,active=None,tick=lambda:None,close=lambda:None)
    path=Path('/c11-paper/causal-candles.sqlite')
    identity=path.lstat()
    def check_store():
        outer.check_locked()
        now=path.lstat()
        assert (now.st_dev,now.st_ino)==(identity.st_dev,identity.st_ino)
        assert h.store.db.execute('PRAGMA database_list').fetchall()==[(0,'main',str(path))]
    h.check_store=check_store
    h.shared_minute=SharedHistoryForwarder(run.queue.limiter,run.wall,start_peer)
    wire=h.shared_minute
    h.minute_admission=MinuteAdmissionLoop(h,wire.lane)
    h.primary_admission=NativePrimaryLane(h,wire.lane)
    run.isolated_history=h
    # The genuine SeedLoader is available, but its verified material is not
    # ready in the first cycle. Make it available only once the existing native
    # shared lane owns the typed ticket. No strategy reject is injected and no
    # local budget cap is modeled on the current policy.
    loader=run.isolated_prior_seed_loader
    assert loader is not None
    run.isolated_prior_seed_loader=None
    cursor_before=[]
    cursor_after=[]
    def current_cursor():
        row=next((row for row in run.worker.freqtrade.feed.latest_owner_observation
                  if row.symbol==symbol),None)
        return run.plan.checkpoint_cursor(run.worker.freqtrade,row,end) if row is not None else None
    assert current_cursor() is None
    initial=len(exact_requests)
    initial_trace=len(advice)
    committed=[]
    owner=worker.freqtrade.strategy._c11_native_entry_owner
    bot=worker.freqtrade
    raw_frames=[]
    holds=[]
    strategy_reads=[]
    existing_inputs=bars.inputs
    def observed_inputs(s,e,at,**kw):
        output=existing_inputs(s,e,at,**kw)
        if (s,e)==(symbol,end) and ACTIVE.get() is not None:
            current=kw.get('primary')
            if current is not None and kw.get('state') is not None:
                strategy_reads.append((at, tuple(row.open_ms for row in current[1]),current[1][-1].close))
        return output
    verdicts=[]
    publish=native_entry_owner.publish
    def observe_verdict(p,e,phase,reason,*args):
        result=publish(p,e,phase,reason,*args)
        if (p,e,phase)==(pair,end,'primary'):
            verdicts.append(reason)
        return result
    bars.inputs=observed_inputs
    for i in range(14):
        reset_process_cycle()
        if run.isolated_prior_seed_loader is None and symbol in h.primary_admission._typed_jobs:
            cursor_before.append(current_cursor())
            run.isolated_prior_seed_loader=loader
        with patch.object(native_entry_owner,'publish',observe_verdict):
            bot.process()
        if run.isolated_prior_seed_loader is not None:
            cursor_after.append(current_cursor())
        ohlcv=bot.strategy.dp.ohlcv(pair,'15m',copy=False,candle_type=bot.config['candle_type_def'])
        if not ohlcv.empty:
            raw_frames.append(exact_frame_end(ohlcv))
        if pair in owner.holds:
            holds.append(owner.holds[pair].end)
        bars_now=tuple(bars.range(symbol,MINUTE,start,end,clock[0]))
        if len(bars_now)==15 and not committed:
            assert [r.close for r in bars_now]==[float(r[4]) for r in raw], 'C11_TYPED_WARM_EXACT_CURRENT_BARS'
            committed.extend(bars_now)
        # Give the actual offline IPC child scheduling time, not permission
        # to cross a future source generation or close.
        time.sleep(.15)
        clock[0]+=100
    bars.inputs=existing_inputs
    run.isolated_prior_seed_loader=loader
    stage={x.get('stage') for x in offers}
    print('C11_TYPED_WARM_SCHEDULER_PREREQUISITES',
          len(cursor_before),sum(type(x) is int for x in cursor_after),
          int(any(s.symbol==symbol and s.end==end for s in run.warm.selected)),
          int(any(s==symbol for s,_ in h.tap.caps)),
          int(end in raw_frames),int(end in holds),flush=True)
    print('C11_TYPED_WARM_PUBLIC_STAGES',*sorted(stage),flush=True)
    reasons=sorted({x['stage_reason'] for x in offers if 'stage_reason' in x})
    if reasons:
        print('C11_TYPED_WARM_REPLY_REASONS',*reasons,flush=True)
    if peer_errors:
        print('C11_TYPED_WARM_PEER_ERRORS',*sorted(set(peer_errors)),flush=True)
    if history_gate:
        print('C11_TYPED_WARM_SCHEDULER_GATE',*sorted(set(history_gate)),flush=True)
    print('C11_TYPED_WARM_WORKER_STAGE',len(typed_requests),len(committed),len(stage),
          int(symbol in h.primary_admission._typed_jobs),flush=True)
    # Match the older pinned native JCT fixture's bounded offline IPC child
    # join. Emit behavior evidence before harness shutdown for any failure.
    wire.close()
    for thread in peers:thread.join(3)
    assert not any(thread.is_alive() for thread in peers),'C11_TYPED_WARM_CHILD_NOT_JOINED'
    assert (len(typed_requests),len(committed))==(1,15) and {
        'RESERVED','GRANT_WRITTEN','REPLY_ACCEPTED','PERSISTED'}<=stage, (
            'C11_TYPED_WARM_NO_EXACT_DATA_RECEIPT',len(typed_requests),len(committed),
            {x.get('stage_reason') for x in offers}, {x.get('reason') for x in offers})
    assert cursor_before==[None] and any(type(x) is int for x in cursor_after), (
        'C11_TYPED_WARM_APPROVED_CHECKPOINT_ARRIVAL_NOT_PROVEN')
    assert not [r for r in exact_requests[initial:] if r[0]==symbol and r[1] in ('1m','5m')], (
        'C11_TYPED_WARM_DUPLICATE_ORIGINAL_WIRE')
    assert end in raw_frames and end in holds, 'C11_TYPED_WARM_NATIVE_PROVIDER_FRAME_OR_HOLD_MISSING'
    actual=tuple(e for e in advice[initial_trace:] if e[1:]==(pair,'ORIGINAL_NATIVE_CALLBACK'))
    print('C11_TYPED_WARM_WORKER_COUNTS',len(typed_requests),len(committed),len(actual),
          len(exact_requests)-initial,flush=True)
    assert len(actual)==1 and (pair,end) in run.warm.claimed, 'C11_TYPED_WARM_ROWS_DO_NOT_REACH_NATIVE_CALLBACK'
    assert len(strategy_reads)==1 and strategy_reads[0][1][-15:]==tuple(range(start,end,MINUTE)) and (
        strategy_reads[0][2]==float(raw[-1][4])), 'C11_TYPED_WARM_ACTUAL_STRATEGY_READ_NOT_EXACT_MINUTES'
    assert len(verdicts)==1 and verdicts[0] in {
        'NO_PRIMARY_SIGNAL','NW15_NO_PRIMARY','RPD5_NOT_LONG_NONNEGATIVE',
        'CLOSED5_REJECTED_BREAK','PRIMARY_SIGNAL_ONLY'}, 'C11_TYPED_WARM_VERDICT_NOT_RETAINED'
    print('C11_TYPED_WARM_ORIGINAL_REASON',verdicts[0],flush=True)
    assert not Trade.get_trades().all(), 'C11_TYPED_WARM_UNEXPECTED_ORDER'
    print('C11_PACKAGED_TYPED_TERMINAL_ORIGINAL_WARM_CALLBACK_ONCE',flush=True)
