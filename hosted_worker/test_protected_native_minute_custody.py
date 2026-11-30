"""Separately prove old valid receipt data is saved without strategy authority."""
from decimal import Decimal
from hashlib import sha256
import json
from threading import get_ident
from types import SimpleNamespace as N

from adapter import StrictInitialReadyAdapter
from capture import Capture,query_for
from causal_bars import CausalBars,MINUTE,QUARTER
from compiled_candidate_factory import OriginalPlan
from coordinator import Ready
from native_shadow_queue import Receipt
from unified_owner import UnifiedScheduler

END=1796075100000
PAIR='FIXTURE/USDT:USDT'
SYMBOL='FIXTUREUSDT'


def run(control):
    now=[END+8000]
    g=10060
    pending=[N(symbol=SYMBOL,pair=PAIR,rank=3,ratio=Decimal('.31'),generation=g,
               received_at=1,expires_ns=(END+26715)*1_000_000)]
    clock=lambda:now[0]
    bot=N(config={'dry_run':True},feed=N(latest_owner_observation=tuple(pending)),
          _owned_revisit_reconciled=True,_owned_revisit_protection_completed=True)
    bot.observed_ranked=lambda row:row in bot.feed.latest_owner_observation
    worker=N(freqtrade=bot)
    plan=OriginalPlan(worker,clock,lambda:clock()*1_000_000,lambda *_:END-QUARTER)
    plan.warm_prepare=lambda *_:True
    plan.warm_minute_span=lambda *_:30
    task,scope,key=plan(bot)[2][0]
    store=CausalBars(':memory:')
    capture=Capture(END,clock)
    ready=Ready(wall=clock,authority=plan.current,original_store=store)
    adapter=StrictInitialReadyAdapter(ready,clock,capture)
    assert adapter.reset(g,END) and adapter.register_original_dispatch(task,scope,key)
    query=query_for(task)
    rows=tuple((t,'100','101','99','100','10',t+MINUTE-1,'1000',1,'0','0','0')
         for t in range(int(query['startTime']),END,MINUTE))
    arrival=END+21880 if control!='late' else END+26716
    now[0]=END+26428 if control!='late' else arrival
    native=Receipt(task,key,task.request,arrival,arrival-task.request,200,None,None,rows)
    trace=dict(method='GET',scheme='https',host='fapi.binance.com',path='/fapi/v1/klines',
               initial_request_uses_tls_verification=True,status=200,request_query=query,
               request_time_ms=task.request,response_time_ms=arrival)
    if control!='unverified':
        capture.records[key]=capture.record(native,trace)
    accepted=adapter.accept_native(native)
    assert accepted is (control not in ('unverified','late'))
    owner=object.__new__(UnifiedScheduler)
    owner.worker=worker
    owner.wall=clock
    owner.marker=(g,END)
    owner.warm=N(selected={scope},readable={},claimed=set())
    owner.commit_and_decide=N(remaining=lambda:500)
    owner.adapter=adapter
    lane=(SYMBOL,MINUTE,int(query['startTime']),END,30)
    owner.covers={lane:scope}
    owner.verified={lane} if accepted else set()
    owner.tickets={lane:key}
    if control=='protected':
        bot._owned_revisit_protection_completed=False
    if control=='wrongscope':
        from dataclasses import replace
        wrong=replace(scope,symbol='BADUSDT')
        owner.covers={lane:wrong}
        owner.warm.selected={wrong}
    if control=='fenced':
        bot.feed.latest_owner_observation=()
    if control=='conflict':
        bad=dict(capture.records[key]);bad['raw_kline_rows']=bad['raw_kline_rows'][:-1]
        capture.records[key]=bad
    if control=='uncertain':
        owner.commit_and_decide.remaining=lambda:0
    assert hasattr(owner,'_preserve_verified_warm_minutes'),'C11_OWNED_TERMINAL_DATA_LOST_AFTER_ROTATION'
    owner._preserve_verified_warm_minutes()
    now[0]=END+31462
    assert adapter.reset(g+1,END)
    assert not adapter.verified_owned_minute(scope,key)
    assert not plan.current(scope,now[0])
    assert not store.range(SYMBOL,MINUTE,END-QUARTER,END,now[0])
    assert not owner.warm.readable and not owner.warm.claimed
    stage=store.db.execute("SELECT 1 FROM sqlite_master WHERE name='native_closed_minute_custody'").fetchone()
    if control is None:
        assert stage is not None, 'C11_OWNED_TERMINAL_DATA_LOST_AFTER_ROTATION'
        generation,arrived,observed,source,pin,body=store.db.execute(
             'SELECT generation,arrived,observed,source_pin,rows_pin,payload FROM native_closed_minute_custody '
             'WHERE symbol=? AND boundary=?',(SYMBOL,END)).fetchone()
        assert (generation,arrived,observed)==(g,END+21880,END+26428)
        assert source==capture.records[key]['row_sha256'] and pin==sha256(body.encode()).hexdigest()
        assert tuple(r[0] for r in json.loads(body))==tuple(range(END-QUARTER,END,MINUTE))
    else:
        assert stage is None, ('C11_UNTRUSTED_TERMINAL_DATA_ACQUIRED_CUSTODY',control)
    store.db.close()


if __name__=='__main__':
    for control in (None,'late','protected','wrongscope','fenced','conflict','unverified','uncertain'):
        run(control)
    print('C11_PROTECTED_NATIVE_MINUTE_PERSISTED_DATA_ONLY_AFTER_FENCE',flush=True)
