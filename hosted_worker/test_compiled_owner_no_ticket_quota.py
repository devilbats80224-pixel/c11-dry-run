"""Real compiled paper-Worker admission: no local cap across same-close rosters."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import sys
from types import SimpleNamespace as N

p=Path(__file__).parent
sys.path[:0]=['/opt/c11_owned_modules','/opt/c11_worker','/opt/c11_worker/ports',
              '/opt/c11_worker/strategy','/opt/c11_worker/sizing']
from causal_bars import CausalBars,ClosedBar,QUARTER as Q
from compiled_candidate_factory import BuildInputs,compiled_factory
from dedicated_queue import Job
from entry_feed import Ranked

E=Q*900
clock=[E+1000]
wire=[]
def forbidden(*_args,**_kwargs):
    wire.append(True)
    raise AssertionError('C11_QUOTA_TEST_UNEXPECTED_WIRE')
class NoNetworkClient:
    def __init__(self):
        self.id='binance'
        self.session=N(send=forbidden,close=lambda:None)
    def fapiPublicGetKlines(self,_):
        return forbidden()
def detached():
    return None
detached.attest_current_sessions=lambda:True
def make_client():
    return NoNetworkClient()
store=CausalBars(':memory:')
feed=N(latest_owner_observation=())
symbols=tuple(f'SYNTH{i:02d}' for i in range(20))
quarters=tuple(ClosedBar(t,t+Q,100.,101.,99.,100.,150.,15000.) for t in range(E-260*Q,E-Q,Q))
for s in symbols:
    store.record(s+'USDT',Q,quarters)
def roster(g):
    return tuple(Ranked(f'{name}/USDT:USDT',name+'USDT',i,Decimal('.30'),g,
                        'source', (E+59_000)*1_000_000)
                 for i,name in enumerate(symbols,1))
feed.latest_owner_observation=roster(1)
worker=N(freqtrade=N(feed=feed,config={'dry_run':True},policy=N(bars=store),
    exchange=N(_api=make_client()),native_paper_exchange=lambda:True,
    observed_ranked=lambda row:row in feed.latest_owner_observation,
    _owned_revisit_reconciled=True,_owned_revisit_no_positions=True,
    position_observer=N(store=N(usd_oi_as_of=forbidden,record_usd_oi=forbidden))))
inputs=BuildInputs(wall=lambda:clock[0],mono=lambda:clock[0]*1_000_000,make_unsigned=lambda _:make_client(),
    checked_public=lambda *_:False,verified_limit=lambda *_:None,install_original_meters=lambda *_:detached,
    transport_attestation=lambda _:True,original_checkpoint_cursor=lambda *_:E-Q,
    protection_due=lambda:False,original_protection_remaining=lambda:900,record=forbidden)
binding,_=compiled_factory(inputs,'a'*64)(worker)
run=binding.scheduler
admissions=[]
prior=None
try:
    for g in range(1,7):
        feed.latest_owner_observation=roster(g)
        pg,end,items=run.plan(worker.freqtrade)
        assert (pg,end,len(items))==(g,E,20) and all(task.tf=='1m' for task,_,_ in items)
        assert run.adapter.reset(g,E)
        if prior is not None:
            assert not run.adapter.register_original_dispatch(*prior), 'C11_FOREIGN_GENERATION_ADMITTED'
        for item in items:
            status=run.adapter.register_original_dispatch(*item)
            admissions.append(status)
            assert not run.adapter.register_original_dispatch(*item), 'C11_SAME_TICKET_ADMITTED_TWICE'
            task,scope,reqid=item
            number=task.ticket+1000
            other_id=reqid.rsplit('.',1)[0]+f'.{number}'
            assert not run.adapter.register_original_dispatch(replace(task,ticket=number),scope,other_id), (
                'C11_SAME_ORIGINAL_SCOPE_LANE_ADMITTED_TWICE')
        prior=items[-1]
    assert all(admissions), ('C11_COMPILED_PAPER_OWNER_ARTIFICIAL_TICKET_CAP',
        len(admissions),sum(admissions),admissions.index(False)+1)
    # Share the very same compiled broker. Real exchange ingress may pause it;
    # high or missing telemetry alone did not deny any of the 120 tickets.
    task,scope,reqid=prior
    budget=run.queue.limiter
    budget.set_scope(scope.generation,E)
    job=Job(reqid,task.symbol,task.generation,E,scope.expires,'1m',1,task,reqid)
    reserved=budget.try_reserve(job)
    assert reserved and budget.try_reserve(job) is None
    budget.release_if_never_sent(reserved)
    budget.optional_wire_fault(429,2500)
    assert budget.try_reserve(job) is None
    clock[0]+=2500
    reserved=budget.try_reserve(job)
    assert reserved
    budget.release_if_never_sent(reserved)
    budget.optional_wire_fault(418,4000)
    assert budget.try_reserve(job) is None
    clock[0]+=4000
    assert budget.try_reserve(job) is not None
    assert not wire
finally:
    run.stop_and_join()
    store.db.close()
print('C11_COMPILED_PAPER_OWNER_120_ADMITTED_AND_PROVIDER_PAUSE_PRESERVED')
