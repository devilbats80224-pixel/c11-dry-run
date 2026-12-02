"""Installed constructors with a blank paper ledger, and synthetic exchange facts."""
import sys
sys.path[:]=["/opt/c11_owned_modules","/opt/c11_worker","/opt/c11_worker/ports"]+[p for p in sys.path if p!="/fixture"]
sys.path.extend(('/opt/c11_background_review','/scratch'))
mode='trial'  # comparison label only: ordinary imports from the immutable image
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch
import os
import time
intent_case=os.environ.get('C11_INTENT_CASE','flat')
incident=os.environ.get('C11_SYNTHETIC_XTF_NEGATIVE')=='yes'
assert intent_case in ('flat','multilane','historical_revision','orphan_entry','orphan_exit','canonical','canonical_history','busy','authority_before','authority_after')
refusal={'canonical':'ATOMIC_CANONICAL_CONFLICT','canonical_history':'ATOMIC_CANONICAL_CONFLICT','busy':'ATOMIC_SQLITE_BUSY','authority_before':'ATOMIC_AUTHORITY_BEFORE_ROWS','authority_after':'ATOMIC_AUTHORITY_AFTER_ROWS'}.get(intent_case)

import aiohttp
import ccxt
import requests
from freqtrade.exchange import Exchange, Binance
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.persistence import Trade
from freqtrade.worker import Worker
from standalone_policy import build_policy
from native_worker import PaperWorker, PaperBot, config_for
import native_worker as native
import sealed_owned_scheduler as pins
import installed_build_inputs as site
from c11_paper_recovery_runner import C11PaperRecoveryRunner
from c11_paper_exchange import C11PaperExchange
from contextlib import contextmanager
import json, tarfile, shutil, re
from paper_runtime import PaperState, verify_state_file
import startup_status
import v4_entry
import entry_feed

ROOT=Path('/c11-paper')
PAIR='STBL/USDT:USDT'
unicode_case=os.environ.get('C11_WARM_UNICODE_CASE')=='yes'
terminal_gap_case=os.environ.get('C11_WARM_TERMINAL_GAP_CASE')=='yes'
ready_basis_case=terminal_gap_case or os.environ.get('C11_WARM_READY_BASIS_CASE')=='yes'
divergent_fallback_case=os.environ.get('C11_WARM_DIVERGENT_FALLBACK_CASE')=='yes'
divergent_fallback=[]
custody_held=os.environ.get('C11_WARM_RENEWED_CUSTODY_HELD')=='yes'
custody_case=custody_held or os.environ.get('C11_WARM_RENEWED_CUSTODY')=='yes'
def replay_verified_provider_cooldown(meter, now):
    from public_meter import PublicWire
    endpoint='https://fapi.binance.com/fapi/v1/time'
    PublicWire(meter,lambda *_:None,lambda:now,lambda:2400).optional_after(
        N(url=endpoint),N(url=endpoint,history=[],status_code=429,
                         headers={'Retry-After':'30'}),{'verify':True})


def custody_stage(stage):
    if custody_case:
        print('C11_CUSTODY_STAGE',stage,flush=True)
paper_lifecycle_case=os.environ.get('C11_WARM_PAPER_LIFECYCLE_CASE')=='yes'
allow_native_simulation=[False]
native_create_order=C11PaperExchange.create_order

def test_create_order(exchange,*args,**kwargs):
    assert paper_lifecycle_case and allow_native_simulation[0], 'NO_PAPER_ORDER_TEST_BOUNDARY'
    assert exchange._config['dry_run'] is True
    return native_create_order(exchange,*args,**kwargs)

unknown_base='牛来' if unicode_case else 'ON'
UNKNOWN_PAIR=unknown_base+'/USDT:USDT'
assert version('freqtrade')=='2026.10' and version('ccxt')=='4.5.90'
assert sha256(Path('/freqtrade/freqtrade/worker.py').read_bytes()).hexdigest()=='9c5a046404f69e061ead72595f8a48f84eb19d9025331f8ff91f3bfebf767f65'
assert Path(Exchange.__init__.__code__.co_filename).is_relative_to('/freqtrade/freqtrade')
assert Path(FreqtradeBot.__init__.__code__.co_filename).is_relative_to('/freqtrade/freqtrade')
assert Path(C11PaperExchange.__init__.__code__.co_filename).is_relative_to('/opt/c11_worker')
assert pins.OWNED_SCHEDULER_FACTORY is pins.OWNED_SCHEDULER_EXPECTED_SEAL is None
assert not any(Path(p).exists() for p in ('/oi20-provider-secret','/oi20-docker-publication','/run/openmarket-credential'))
if os.environ.get('C11_CI_PAPER_CRASH_PHASE')=='recover':
    assert os.environ.get('C11_CI_DURABLE_FILL_RESTART') in ('yes','clean') and paper_lifecycle_case
    assert Path(__file__).resolve()==Path('/proof/warm_acceptance.py') and (ROOT/'trades.c11.paper.sqlite').is_file(), (
        'C11_CRASH_EXPECTED_DISPOSABLE_LEDGER_MISSING')
else:
    assert not list(ROOT.iterdir()), 'C11_CRASH_FIXTURE_EXPECTED_EMPTY_LEDGER'
os.umask(0o077)
events=[]
def reject_wire(*args,**kwargs):
    events.append('PROHIBITED_WIRE')
    raise AssertionError('FIXTURE_WIRE_FORBIDDEN')
async def reject_wire_async(*args,ssl=True,**kwargs):
    reject_wire()
def seed_public_exchange_markets(exchange, *, reload):
    assert type(exchange) is C11PaperExchange and reload is True
    assert exchange._config['dry_run'] is True
    assert exchange._api.id == exchange._api_async.id == 'binance'
    assert not any(getattr(api,k,None) for api in (exchange._api,exchange._api_async) for k in ('apiKey','secret','password'))
    async def initialize():
        exchange._api_async.open()
        assert type(exchange._api_async.session) is aiohttp.ClientSession
        # Stand-in physical response, but this is the actual original guarded
        # async CCXT public lookup which normal market bootstrap itself uses.
        info=await exchange._api_async.fapiPublicGetExchangeInfo()
        assert info['timezone']=='UTC'
    if os.environ.get('C11_CI_PAPER_CRASH_PHASE')!='recover':
        exchange.loop.run_until_complete(initialize())
    exchange._api_async.set_markets([dict(
        id=base+'USDT',symbol=pair,base=base,quote='USDT',settle='USDT',
        baseId=base,quoteId='USDT',settleId='USDT',type='swap',
        spot=False,swap=True,future=False,option=False,margin=False,
        active=True,contract=True,linear=True,inverse=False,contractSize=1,
        maker=0.0002,taker=0.0005,precision={'amount':0.001,'price':0.001},
        limits={'amount':{'min':0.001,'max':100000},'price':{'min':0.001,'max':10000},
                'cost':{'min':5,'max':None},'leverage':{'min':1,'max':20}},
        info={'contractType':'PERPETUAL','status':'TRADING','onboardDate':SEED['origin_ms']}) for base,pair in (('STBL',PAIR),(unknown_base,UNKNOWN_PAIR))])
    events.append('synthetic-public-metadata')

from urllib.parse import urlsplit,parse_qs
from docker_observer import DockerObserver,CaptureBridge
from observer_rpc import ObserverClient
import packaged_entry
from hashlib import sha256
import sqlite3
W=json.load(open('/fixture/WIRE_PRIVATE.json')); E=W['E']
MIX=json.load(open('/fixture/MIXED_WIRE_PRIVATE.json'))
assert MIX['E']==E and MIX['g']==W['generation'] and MIX['pub']==W['actual_page'] and MIX['expiry']==W['expiry']
MISSING=unknown_base+'USDT'
B='a'*64
SEED=json.load(open('/fixture/STBL_SEED.json'))
assert SEED['symbol']=='STBLUSDT' and SEED['artifact_available_ms']<E and SEED['end_ms']+21*300000==E
MODE=os.environ.get('C11_ISOLATED_CASE','proof_then_revisit')
assert MODE in {'proof_then_revisit','observe_default'}
paths=[]
exact_requests=[]
held_book_price=[]
held_book_receipts=[]
def valid(q):
    p=urlsplit(str(q))
    assert p.scheme=='https' and p.hostname=='fapi.binance.com'
    paths.append(p.path)
    if p.path=='/fapi/v1/exchangeInfo':return {'timezone':'UTC','symbols':[]}
    if custody_held and held_book_price and p.path=='/fapi/v1/depth':
        params=parse_qs(p.query)
        assert params['symbol']==[MISSING] and set(params)<= {'symbol','limit'}, (
            'C11_CUSTODY_UNEXPECTED_PEER_PUBLIC_DEPTH_IDENTITY')
        # Synthetic timely public orderbook observation. This is not tagged
        # as archived current depth nor as an execution price.
        at=clock[0]
        price=held_book_price[0]
        levels=max(1,int(params.get('limit',['5'])[0]))
        held_book_receipts.append(at)
        return dict(lastUpdateId=at, E=at, T=at,
            bids=[[str(price-Decimal(i)*price/100_000),'10000'] for i in range(levels)],
            asks=[[str(price+Decimal(i+1)*price/100_000),'10000'] for i in range(levels)])
    assert p.path=='/fapi/v1/klines',f'UNAVAILABLE_OFFLINE_PUBLIC_PATH:{p.path}'
    fields=parse_qs(p.query); tf=fields.get('interval',[''])[0]; start=int(fields.get('startTime',['0'])[0]); end=int(fields.get('endTime',[str(E-1)])[0]);lim=int(fields.get('limit',['500'])[0])
    assert fields['symbol'] in (['STBLUSDT'],[MISSING])
    exact_requests.append((fields['symbol'][0],tf,lim))
    if ready_basis_case and tf!='1m':raise AssertionError('C11_READY_BASIS_REQUESTED_WIDE_WIRE')
    rr=W['actual_public_receipts'] if fields['symbol']==['STBLUSDT'] else tuple(MIX['rows']['ONUSDT'].values())
    for x in rr:
      if x['timeframe']==tf:
        assert x['receive_ms']<=clock[0],('no time travel',fields['symbol'],tf,clock[0],x['receive_ms'])
        source=x['raw_kline_rows']
        if tf=='1m' and lim==45:
          earlier=json.load(open('/proof/earlier.json'))
          u=next(r for r in earlier['receipts'] if (r['symbol'],r['timeframe'],r['limit'])==('STBLUSDT','1m',30))
          assert earlier['end_ms']==E-2*900000 and u['receive_ms']<E
          source=u['raw_kline_rows']+source
        rows=[r for r in source if start<=r[0]<=end][-lim:]
        if tf=='1m' and lim==45: assert len(rows)==45 and rows[0][0]==E-45*60000
        print('ARCHIVED_PUBLIC_SEND',tf,start,end,lim,len(rows),clock[0]-E,x['receive_ms']-E,flush=True)
        if incident and fields['symbol']==['STBLUSDT'] and tf=='5m' and lim==21:
          # Recorded failure modality only, not historical source or OPG live tape.
          rows=[list(row) for row in rows]
          rows[-1][5]=str(Decimal(rows[-1][5])+Decimal('0.01'))
        return rows
    raise ValueError(f'NO_ARCHIVED_INTERVAL:{tf}')
def send(self,request,**kwargs):
    assert request.method=='GET'
    parsed=urlsplit(request.url)
    if parsed.path=='/futures/data/openInterestHist':
        # Offline-only rows; never treat this mock USD value as market proof.
        # Keep this endpoint separate from the candle-count contract.
        fields=parse_qs(parsed.query)
        assert (parsed.scheme=='https' and parsed.netloc=='fapi.binance.com'
                and not request.body and not request.headers.get('Authorization')
                and not request.headers.get('X-MBX-APIKEY') and kwargs.get('verify') is True
                and kwargs.get('allow_redirects') is False
                and set(fields)=={'symbol','period','startTime','endTime','limit'}
                and fields['symbol'] in (['STBLUSDT'],[MISSING])
                and fields['period']==['5m'] and fields['limit']==['1']
                and fields['startTime']==fields['endTime']), 'C11_OFFLINE_PUBLIC_OI_SCOPE'
        stamp=int(fields['endTime'][0])
        assert 0<stamp<=clock[0] and stamp%300_000==0, 'C11_OFFLINE_PUBLIC_OI_CLOCK'
        r=requests.Response()
        r.status_code=200
        r.url=request.url
        r._content=json.dumps([dict(symbol=fields['symbol'][0],timestamp=stamp,
                                    sumOpenInterestValue='100')]).encode()
        r._content_consumed=True
        return r
    rows=valid(request.url)
    r=requests.Response(); r.status_code=200; r.headers['Content-Type']='application/json';r.headers['x-mbx-used-weight-1m']='12';r._content=json.dumps(rows).encode();r.url=request.url;r.request=request
    r.history=[]; return r
class AsyncResponse:
 status=200
 reason='OK'
 history=()
 headers={'Content-Type':'application/json','x-mbx-used-weight-1m':'12'}
 def __init__(self,url,rows):
    self.url=url
    self.body=json.dumps(rows)
 async def __aenter__(self):return self
 async def __aexit__(self,*a):return None
 async def text(self,*a,**k):return self.body
 async def json(self,*a,**k):return json.loads(self.body)
 async def read(self,*a,**k):return self.body.encode()
 def release(self):pass
async def async_send(self,method,url,*,ssl=True,**kwargs):
    assert method=='GET'
    return AsyncResponse(url,valid(url))
class ReplayPublication:
    def response(self,nonce):
        raw=W['actual_page']
        if getattr(self,'late_fixture',False):
            from datetime import datetime,timezone,timedelta
            first=datetime.fromtimestamp(clock[0]/1000,timezone.utc)
            fresh={**raw,'generation':self.late_fixture,'received_at':first.isoformat(),
                   'lease_until':(first+timedelta(seconds=60)).isoformat()}
            return {**fresh,'nonce':nonce,'status':'FRESH','left_ms':60_000}
        if custody_case:
            from datetime import datetime,timezone
            cutoff=E+26715
            # Scenario reconstructs when this roster was published, not the
            # collector's TTL. Keep the real 60s provider lease and observe
            # only the remaining part; don't backdate the observer receipt.
            source=cutoff-60_000
            assert source<=clock[0]<cutoff, 'C11_CUSTODY_FIXTURE_OLD_PUBLICATION_OUTSIDE_LEASE'
            raw={**raw,'received_at':datetime.fromtimestamp(source/1000,timezone.utc).isoformat(),
                 'lease_until':datetime.fromtimestamp(cutoff/1000,timezone.utc).isoformat()}
            return {**raw,'nonce':nonce,'status':'FRESH','left_ms':cutoff-clock[0]}
        if unicode_case:
            # Synthetic contract alias only: reuse harmless fixture candles as
            # injected transport response; never claim historical Chinese data.
            assert sum(x['symbol']=='ONUSDT' for x in raw['rows'])==1
            raw={**raw,'rows':[{**x,'symbol':MISSING} if x['symbol']=='ONUSDT' else x
                               for x in raw['rows']]}
        return {**raw,'nonce':nonce,'status':'FRESH','left_ms':W['expiry']-clock[0]}
def main(outer):
    custody_stage('ENTER_WORKER')
    manifest=Path('/opt/c11_owned_modules/release_stage_runtime.json').read_bytes()
    h=sha256(manifest).hexdigest()
    assert h==os.environ['C11_EXACT_FINAL_RUNTIME_SHA']
    locked_stage=json.loads(manifest)
    assert locked_stage['release_enabled'] is False
    import adapter,coordinator,dedicated_queue,shared_native_budget,unified_owner,stage_pin
    for m in (adapter,coordinator,dedicated_queue,shared_native_budget,unified_owner):
        assert Path(m.__file__) == Path('/opt/c11_owned_modules')/(m.__name__+'.py')
    assert Path(native.__file__)==Path('/opt/c11_worker/native_worker.py')
    assert stage_pin.RUNTIME_SHA==h
    expected_final = os.environ['C11_OFFLINE_EXPECT_BAKED_SCOPE'] == 'yes'
    assert (stage_pin.AUTH_SHA is not None) is expected_final
    assert Path('/opt/c11_owned_modules/fresh_owner_scope.json').is_file() is expected_final
    from inspect import getsource
    import release_stage
    from authorization_boundary import validate_baked
    assert not validate_baked(None,stage_pin.AUTH_SHA,h,stage_pin.CATALOG_SHA,E)
    activation_source=getsource(release_stage.activate)
    print('PROVED_BAKED_SCOPE_PRESENT_NO_ACTIVATION_CALLED',flush=True)
    assert 'fresh_owner_scope.json' in activation_source and 'return 2' in activation_source
    assert (stage_pin.AUTH_SHA is not None) is expected_final
    # Scope is intentionally not loaded or consumed by this test. No use
    # of activate(): ABI and native engine provenance, not an authorization test.
    from release_stage import check as check_image
    # Check file custody at the combined fixture review time, not the earlier
    # warm market event. No closed cache is supplied to this warm worker.
    check_ms=os.environ.get("C11_ARCHIVE_CATALOG_CHECK_MS")
    if check_ms is None:
        check_image()
    else:
        assert check_ms.isdecimal()
        with patch.object(time,'time_ns',lambda:int(check_ms)*1_000_000):
            check_image()
    print('ORDINARY_PACKAGE_MODULES_NO_INJECTED_OVERLAY',flush=True)
    for filename,pin in locked_stage['files'].items():
        p=Path(filename)
        assert os.statvfs(p).f_flag&os.ST_RDONLY and sha256(p.read_bytes()).hexdigest()==pin
    print('PINNED_RELEASE_PACKAGE_RUNTIME_MANIFEST_READBACK',h,flush=True)
    import startup_status
    o=DockerObserver(ROOT/'docker-observer.sqlite',B)
    f=None
    custody_stage('VERIFIED_RUNTIME_MANIFEST')
    publication=ReplayPublication()
    b=CaptureBridge(publication,o,B,lambda:f.classification)
    b.send(dict(op='C11_PAPER_BRIDGE_V1',nonce='0'*32));b.receive(2)
    f=entry_feed.EntryFeed(b,1)
    f.classification=N(verified={'STBLUSDT':PAIR,MISSING:UNKNOWN_PAIR},body_sha256=MIX['meta'],received_monotonic_ns=time.monotonic_ns())
    obs=ObserverClient(b,B,docked_current=True)
    got=tuple(x.symbol for x in f.read())
    assert got==(MISSING,'STBLUSDT'),got
    assert f.tracking_pairs()==(UNKNOWN_PAIR,PAIR),f.tracking_pairs()
    custody_stage('INITIAL_NATIVE_ROSTER_VERIFIED')
    cfg=config_for(1000.0,[UNKNOWN_PAIR,PAIR])
    assert cfg['dry_run'] and not cfg['exchange'].get('key')
    seal=sha256(Path('/opt/c11_owned_modules/compiled_candidate_factory.py').read_bytes()).hexdigest()
    advice=[]
    terminal=[]
    def verify_renewed_scope_delivery(w,sc,first_hold,observed_ready,lane,f,publication,ready_clock,advice,offset):
        # Independent reconstructed delivery scenario: keep the exact
        # committed original rows, original readiness proof and the
        # original pending scope; reset only the isolated delivery markers.
        # This does not assert that the first callback was never attempted
        # in the initial scenario (that scenario is checked above).
        assert first_hold is not None and first_hold.end==E
        assert E+offset<observed_ready+60_000
        assert (E+offset<first_hold.expires)==(offset<60_000)
        clock[0]=E+offset
        publication.late_fixture=f.generation_floor+1
        refreshed=tuple(f.read())
        fresh=next(x for x in refreshed if x.pair==PAIR)
        assert fresh.generation==publication.late_fixture and fresh.generation>first_hold.generation
        assert w.freqtrade.observed_ranked(fresh) and not sc.plan.current(first_hold,clock[0])
        assert ready_clock(fresh,E,clock[0])==observed_ready
        sc.warm.claimed.remove((PAIR,E))
        lane.spent.discard((PAIR,E))
        lane.holds[PAIR]=first_hold
        wire_scope=lambda:sum(symbol==fresh.symbol for symbol,_,_ in exact_requests)
        baseline_wire=wire_scope()
        strategy=w.freqtrade.strategy
        policy=w.freqtrade.policy
        native_inputs=policy.bars.inputs
        original_proof=sc.warm.readable[(PAIR,fresh.symbol,E)]
        budget_case=(offset==31_462 and os.environ.get('C11_WARM_RENEWAL_SHARED_BUDGET')=='yes')
        if budget_case:
            from shared_native_budget import SharedNativeBudget
            from dedicated_queue import Job
            # A fully exhausted external IP snapshot prevents a renewed
            # native fetch. No authority or quota is increased for delivery.
            meter=SharedNativeBudget(sc.wall)
            meter.set_scope(fresh.generation,E)
            replay_verified_provider_cooldown(meter,clock[0])
            offer=Job('fixture-budget-check',fresh.symbol,fresh.generation,E,
                      max(E+59_999,clock[0]+250),'1m',1,None,'fixture-budget-check')
            assert meter.try_reserve(offer) is None and meter.last_reserve_status=='submit_rate', (
                'C11_WARM_BUDGET_FRESH_WIRE_WAS_NOT_DENIED')
            assert not meter.sent and not meter.pending and meter.costs==(0,0)
            # Readable provenance must remain bound to the original pair/close.
            assert not sc.warm.arm_late(first_hold,UNKNOWN_PAIR,E)
            assert not sc.warm.arm_late(first_hold,PAIR,E+QUARTER)
            key=(PAIR,fresh.symbol,E)
            lost=sc.warm.readable.pop(key)
            try:
                assert not sc.warm.arm_late(first_hold,PAIR,E), 'C11_WARM_BUDGET_ABSENT_DATA_DELIVERED'
            finally:
                sc.warm.readable[key]=lost
            with patch.object(w.freqtrade,'_owned_revisit_reconciled',False):
                assert not sc.warm.arm_late(first_hold,PAIR,E), 'C11_WARM_BUDGET_UNREADY_PROTECTION_DELIVERED'
            assert sc.warm.late is None
        from c11_primary_decision_seam_v1.exact_rpd5_join import join
        from contextlib import ExitStack
        from primary_coverage_gate import NativePrimaryHandoff
        actual=[]
        flow=[]
        def wrapper(label,original):
            def deliver(*args,**kwargs):
                tracked=hasattr(w.freqtrade,'_c11_native_primary_handoff')
                if tracked:flow.append(label+'_ENTER')
                try:
                    result=original(*args,**kwargs)
                except Exception:
                    if tracked:flow.append(label+'_EXCEPTION')
                    raise
                if tracked:
                    flow.append(label+('_NONE' if result is None else '_VALUE'))
                return result
            return deliver
        def observe_native_inputs(symbol,end,as_of,**kwargs):
            value=native_inputs(symbol,end,as_of,**kwargs)
            if symbol==fresh.symbol and hasattr(w.freqtrade,'_c11_native_primary_handoff'):
                actual.append((end,as_of,kwargs,value))
            return value
        with ExitStack() as witnesses:
            for owner,name,label in (
                (strategy,'primary_inputs','STRATEGY'),
                (f,'candidate','RANK'),
                (policy,'primary_inputs','POLICY'),
                (NativePrimaryHandoff,'validated_expiry','EXPIRY'),
                (NativePrimaryHandoff,'resolve','RESOLVE'),
            ):
                witnesses.enter_context(patch.object(owner,name,wrapper(label,getattr(owner,name))))
            witnesses.enter_context(patch.object(policy.bars,'inputs',side_effect=observe_native_inputs))
            if budget_case:
                active_meter=sc.queue.limiter
                witnesses.enter_context(patch.object(active_meter,'optional_pause_until',active_meter.optional_pause_until))
                replay_verified_provider_cooldown(active_meter,clock[0])
            w.freqtrade.process()
            strategy.analyze_pair(PAIR)
        print('C11_LATE_DELIVERY_FLOW',*flow[:42],flush=True)
        calls=[a for a in advice if a==(offset,PAIR,'ORIGINAL_NATIVE_CALLBACK')]
        print('C11_LATE_DELIVERY_COUNTS',len(calls),len(actual),wire_scope()-baseline_wire,flush=True)
        assert len(calls)==1 and len(actual)==1, (
            'C11_LATE_ORIGINAL_WORKER_NO_CALLBACK_OR_NATIVE_INPUT',len(calls),len(actual))
        end,read_at,received,evidence=actual[0]
        assert (end,read_at)==(E,clock[0])
        if offset>=60_000:
            assert read_at<received['valid_until_ms']
        else:
            assert received.get('valid_until_ms') is None
        assert received['primary'] is original_proof.primary and received['state'] is original_proof.closed
        assert w.freqtrade.observed_ranked(fresh)
        signal=received['primary'][2].status
        state=received['state']
        rpd_status,_=join(state.scope,read_at,[state])
        assert state.known and rpd_status in ('PASS','VETO') and signal!='UNKNOWN'
        assert (evidence is not None)==(signal=='NW15_PRIMARY_SIGNAL' and rpd_status=='PASS'), (
            'C11_LATE_NATIVE_RESULT_DIVERGES_FROM_ORIGINAL_RULES',signal,rpd_status)
        print('C11_LATE_ORIGINAL_RESULT',signal,rpd_status,flush=True)
        print('C11_FRESH_READY_OFFSET_MS',offset,flush=True)
        assert wire_scope()==baseline_wire and not Trade.get_trades().all()
        print('C11_LATE_ORIGINAL_WORKER_ONE_CALLBACK_VALID_INPUT_NO_WIRE',flush=True)
        if budget_case:
            print('C11_WARM_BUDGET_FRESH_SCOPE_ONE_CALLBACK_WITHOUT_EXTRA_WIRE',flush=True)

    def trace(pair,status):
        advice.append((clock[0]-E,pair,status))
        print('ACTUAL_ORIGINAL_ADVICE',status,flush=True)
    from durable_loader import SeedLoader
    from outer_seed_lock import ScopedSeedFactory
    seed_scope=ScopedSeedFactory(review_catalog=Path('/fixture/seed_catalog'),
                  review_pin='928ff248adb9a127d9788e6e362e73df82d1c125d9444911104defe05e2ff78f',
                  runtime_manifest_sha=h,expected_manifest_sha=os.environ['C11_EXACT_FINAL_RUNTIME_SHA'],isolated_test=True)
    try:seed_scope.open(None,None)
    except ValueError as e:assert str(e)=='C11_EXISTING_OUTER_WRITER_REQUIRED'
    else:raise AssertionError('ATTACH_WITHOUT_EXISTING_WRITER')
    from owner_history_binding import OfflineHistoryReview
    review=OfflineHistoryReview()
    deactivate=seed_scope.activate(outer)
    with patch.object(requests.Session,'send',send),patch.object(aiohttp.ClientSession,'_request',async_send),          patch.object(Exchange,'_load_async_markets',seed_public_exchange_markets),patch.object(Exchange,'check_time_offset',lambda _:None),          patch.object(Binance,'fill_leverage_tiers',lambda _:None),patch.object(Binance,'ft_additional_exchange_init',lambda _:None),          patch.object(C11PaperExchange,'create_order',test_create_order), \
         patch.object(native,'OWNED_SCHEDULER_FACTORY',site.installed_site_factory(seal,trace,diagnostic_sink=terminal.append,prior_seed_factory=seed_scope.open,history_review=review)),patch.object(native,'OWNED_SCHEDULER_EXPECTED_SEAL',seal):
      from causal_bars import SegmentStart,ClosedBar,CausalBars
      from native_candles import NativeCandles
      from durable_loader import SeedLoader
      # Archive-to-canonical fixture at actual historical receipt, not earlier.
      def prime_unknown(policy):
        for tf,x in MIX['rows']['ONUSDT'].items():
          assert x['receive_ms']<=clock[0]
          width={'1m':60000,'15m':900000}[tf]
          policy.bars.record(MISSING,width,[ClosedBar(int(z[0]),x['receive_ms'],*(float(v) for v in z[1:6]),float(z[7])) for z in x['raw_kline_rows'] if not (tf=='15m' and z[0]==E-17*900000)])
      from rpd_checkpoint import RpdState
      policy=build_policy(ROOT)
      assert policy.bars.db.execute('SELECT count(*) FROM rpd_checkpoint').fetchone()==(0,)
      frozen_extra={}
      if intent_case=='multilane':
          from dataclasses import replace
          for capture in W['actual_public_receipts']:
              width={'1m':60000,'5m':300000,'15m':900000}[capture['timeframe']]
              raw=capture['raw_kline_rows'][-2]
              clean=ClosedBar(raw[0],capture['receive_ms'],*(float(raw[k]) for k in (1,2,3,4,5,7)))
              older=replace(clean,received_ms=clean.open_ms+width+1,volume=clean.volume+1.)
              policy.bars.record('STBLUSDT',width,(older,))
              frozen_extra[width]=(older,clean)
      pending=None
      import historical_version as history
      assert Path(history.__file__).parent==Path('/opt/c11_owned_modules')
      assert history.installed_catalog(h) is None
      if intent_case=='historical_revision':
          from dataclasses import replace
          from causal_bars import QUARTER
          raw15=next(x for x in W['actual_public_receipts'] if x['timeframe']=='15m')
          wl=raw15['raw_kline_rows'][-94]
          rk='STBLUSDT'
          zone='STBL/USDT:USDT|BINANCE_USDM'
          new=ClosedBar(wl[0],raw15['receive_ms'],*(float(wl[j]) for j in (1,2,3,4,5,7)))
          old=replace(new,received_ms=new.open_ms+QUARTER+1,quote=new.quote+1.)
          policy.bars.record(rk,QUARTER,(old,))
          # No source/approval simulation injected except the review catalogue.
          # This isolated alternate uses a plainly synthetic prior and review.
          certify=history.compile_catalog(json.dumps(dict(schema=history.REVIEW_TYPE,rows=[
              dict(symbol=rk,pair=PAIR,origin=SEED['origin_ms'],open_ms=old.open_ms,
                   prior_seen_ms=old.received_ms,reference_seen_ms=E-2,reviewed_ms=E-1,
                   field_mask=32,old_pin=history.signature(zone,rk,QUARTER,old),
                   revised_pin=history.signature(zone,rk,QUARTER,new),
                   source_sha='e'*64,custody_sha='f'*64)])))
          pending=patch.object(history,'installed_catalog',lambda pin:certify if pin==h else None)
          pending.start()
      try:
          w=PaperWorker(cfg,policy,f,obs)
          custody_stage('WORKER_CONSTRUCTED')
      finally:
          if pending is not None:pending.stop()

      try:
        # Test-only tracing; no delay in the native call chain.
        learner=getattr(w._c11_owned_scheduler,'active',w._c11_owned_scheduler)
        assert learner is not None
        amendment=[]
        if intent_case in ('multilane','orphan_exit'):
            from multilane_history_view import AuditedKey,FrozenReadView,rowpin,digest,enc,ENABLED
            from prospective_derivation import Prior,restore_memory
            from threading import get_ident
            assert ENABLED is False
            class ResearchSource:
              def claims(self,scope):
                return (scope.pair,scope.symbol,scope.end)==(PAIR,'STBLUSDT',E)
              def __call__(self,scope,batches,orig_adapter):
                assert self.claims(scope) and intent_case=='multilane'
                assert learner.scheduler.plan.current(scope,clock[0]) and orig_adapter is learner.scheduler.adapter
                assert w.freqtrade._owned_revisit_no_positions is True and w.freqtrade._owned_revisit_reconciled is True
                seed=SEED
                payload=dict(derived_state=dict(rpd_state=seed['rpd_state'],
                   atr={'300000':seed['atr']['5m'],'900000':seed['atr']['15m']}))
                raw=enc(payload); pin=digest(raw)
                prior=Prior(scope.symbol,seed['origin_ms'],seed['end_ms'],seed['artifact_available_ms'],pin,raw)
                db,atr,segment=restore_memory(prior)
                try:
                    receipt_time=max(q.received_ms for _,rs in batches for q in rs)
                    for width,rr in batches:
                        if width in (300000,900000):
                            db.record(scope.symbol,width,tuple(r for r in rr if r.open_ms>=prior.cursor))
                            assert atr.extend(scope.symbol,width,segment,E,receipt_time)==E
                    derived=db.rpd_progress(scope.symbol,E,receipt_time)
                    assert derived.next_open==E
                    material=enc(dict(rpd_state=json.loads(derived.pack()),
                       atr={str(k):dict(latest=atr.sample(scope.symbol,k,segment,E,receipt_time),
                            previous=atr.sample(scope.symbol,k,segment,E-k,receipt_time)) for k in (300000,900000)}))
                finally:db.db.close()
                keys=tuple(AuditedKey(width,a.open_ms,a.received_ms,E-2,rowpin(a,a.received_ms),rowpin(b,E-2))
                           for width,(a,b) in sorted(frozen_extra.items()))
                sel=FrozenReadView(scope.pair,scope.symbol,scope.generation,E,scope.expires,
                      get_ident(),seed['origin_ms'],clock[0],E-1,pin,
                      digest(enc(tuple((z,w) for z,w in sorted((r['row_sha256'],r['receive_ms']) for r in W['actual_public_receipts'])))),
                      digest(material),material,keys,batches)
                amendment.append(sel)
                return sel
            learner.scheduler.commit_and_decide.multilane_prepare=ResearchSource()

        if pending is not None:
            site_instance=learner.scheduler.commit_and_decide
            assert site_instance.historical is not None,'TEST_REVIEW_NOT_BOUND'
            srcprep=history.HistoricalVersion.prepare
            def traced(hh,st,scope,groups):
                rt=srcprep(hh,st,scope,groups)
                m=hh.market(scope); seg=st.segment(scope.symbol)
                print('ISOLATED_TEST_REVISION_PREPARE',rt is not None,hh.protection(scope),
                      type(m) is dict,seg is not None,flush=True)
                return rt
            extratest=patch.object(history.HistoricalVersion,'prepare',traced)
            extratest.start()
        assert learner.scheduler.queue.limiter is w._c11_bootstrap_rate.watcher.budget
        stake=cfg['stake_currency']
        wallet_start=w.freqtrade.wallets.get_total(stake)
        assert type(wallet_start) in (float,int) and wallet_start==1000.0, wallet_start
        import durable_loader as dl
        import tempfile
        a = SeedLoader.__new__(SeedLoader)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'regular').write_bytes(b'ok')
            (root/'symlink').symlink_to(root/'regular')
            os.link(root/'regular',root/'hardlink')
            a.fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:
                for unsafe in ('symlink','hardlink'):
                    try:a.read(unsafe,64)
                    except (OSError,dl.Hold):pass
                    else:raise AssertionError('CATALOG_UNSAFE_FILE_TYPE_ACCEPTED')
            finally:os.close(a.fd)
            try:
                SeedLoader(store=policy.bars,plan=learner.scheduler.plan,catalog=root,review_pin='0'*64)
            except dl.Hold as err:assert str(err)=='IMMUTABLE_CATALOG_REQUIRED'
            else:raise AssertionError('WRITABLE_CATALOG_ACCEPTED')
        print('DURABLE_CATALOG_REFUSES_SYMLINK_HARDLINK_AND_MUTABLE_MOUNT',flush=True)
        loader=learner.scheduler.isolated_prior_seed_loader
        assert type(loader) is SeedLoader and loader.store is policy.bars
        from outer_seed_lock import GUARD_PATH
        assert loader.reviewed_store.valid(policy.bars,GUARD_PATH,loader.pin)
        try:seed_scope.open(w,learner.scheduler.plan)
        except ValueError as e:assert str(e)=='C11_ONE_LOADER_PER_OUTER_WRITER'
        else:raise AssertionError('DUPLICATE_SEED_WRITER')
        import fcntl
        fd=os.open('/c11-paper/c11-paper.writer.lock',os.O_RDONLY|os.O_NOFOLLOW)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:pass
            else:raise AssertionError('SECOND_WRITER_ACQUIRED_EXISTING_LOCK')
        finally:os.close(fd)
        print('EXACT_EXISTING_OUTER_LOCK_SOLE_WRITER_SAME_LEDGER',flush=True)

        from binding import Evidence,bind,canonical
        prospective=SeedLoader(store=policy.bars,plan=learner.scheduler.plan,catalog=Path('/opt/c11-reviewed-seeds'),
                               review_pin=stage_pin.CATALOG_SHA)
        try:
            # Component eligibility uses future virtual clock and stipulated
            # roster contract only. Not an authenticated event or a write.
            nm=1795532400000
            test=[]
            symbols=tuple(sorted(json.loads(prospective.review)['slots']))
            assert len(symbols)==7 and {'OPGUSDT','PHAROSUSDT'}<=set(symbols)
            for symbol in symbols:
                x=json.loads(prospective.asset_bytes['seed',symbol])
                identity=x['contract']['payload']
                def only_probe(e,now):
                    return bind(e,now_ms=now,identity=identity,review=prospective.review,review_sha=prospective.pin,
                         read_asset=lambda role,sym:prospective.asset_bytes.get((role,sym)),is_current=lambda *_:True,
                         native_validate=lambda b:RpdState.restore(b.decode('ascii')).pack().encode('ascii'),wall_now=lambda:now)
                e=Evidence(396,symbol,symbol[:-4]+'/USDT:USDT',E,E-1,E+42_000)
                _,label=only_probe(e,E+2_000)
                assert label=='SOURCE_RECORD_PIN',(symbol,label)
                if symbol=='OPGUSDT':continue  # Real donor unavailable in old archived fixture.
                e=Evidence(2000,symbol,symbol[:-4]+'/USDT:USDT',nm,nm-1,nm+42_000)
                b,label=only_probe(e,nm+2_000)
                assert label=='PRIOR_CURSOR_SOURCE_BOUND_ONLY',(symbol,label)
                test.append((symbol,b.tail_bars))
            assert policy.bars.db.execute('SELECT count(*) FROM rpd_checkpoint').fetchone()==(0,)
            print('ACTUAL_APPROVED_SIX_CATALOG_NATIVE_PARSE_NO_BACKDATE_NO_WRITE',test,flush=True)
        finally:prospective.close()
        observed=learner.scheduler.queue.limiter
        assert observed.meta==((E-120)//60_000,12,2400) and observed.costs==(1,1), (observed.meta,observed.costs)
        assert paths==['/fapi/v1/exchangeInfo']
        from time import perf_counter_ns
        clock[0]=E+1800
        # Test only a distinct SQLite lock on the disposable CausalBars file;
        # then allow the unmodified Worker to invoke binding next cycle.
        lease_before=getattr(w.freqtrade,'_owned_original_cycle_deadline_ns',None)
        w.freqtrade._owned_original_cycle_deadline_ns=time.monotonic_ns()+1_000_000_000
        lock=sqlite3.connect('/c11-paper/causal-candles.sqlite')
        try:
            lock.execute('BEGIN EXCLUSIVE')
            at=perf_counter_ns()
            loader.apply_held(w.freqtrade)
            elapsed=(perf_counter_ns()-at)//1000
            assert elapsed<250_000 and 'STBLUSDT' not in loader.status,(elapsed,loader.status)
            print('LOCKED_SCRATCH_STORE_FAST_HOLD_AND_RETRY_ELIGIBLE_US',elapsed,flush=True)
        finally:
            lock.rollback()
            lock.close()
            w.freqtrade._owned_original_cycle_deadline_ns=lease_before
        rollover=[]
        original_set_scope=observed.set_scope
        def track_set_scope(g,end):
            original_set_scope(g,end)
            if end==E and not rollover:
                rollover.append((observed.costs,tuple(observed.boundary_spend),observed.meta))
                print('NATIVE_AUTHENTIC_CURRENT_SPEND_BEFORE_OPTIONAL_RESERVE',rollover[0],flush=True)
                if os.environ.get('C11_MIXED_HISTORY_PRESSURE')=='yes':
                    from primary_only_route import PrimaryMinuteJob
                    # Test load ONLY: charge a synthetic seven-symbol history
                    # tape on the installed meter before genuine Freqtrade
                    # analysis. The replay sink does not send this load over
                    # the network or certify synthetic candles or decisions.
                    for _ in range(25):
                        observed.account_incumbent_before_wire(2)
                    for peer in range(7):
                        right=E
                        for part in range(8):
                            left=right-(495 if part<7 else 435)*60_000
                            page=PrimaryMinuteJob(f'SYNTH{peer}USDT',g,E,E+60_000,left,right,
                                                  f'{2**120+8*peer+part:032x}')
                            assert page.valid(clock[0])
                            token=observed.try_reserve_history(page)
                            assert token is not None, ('C11_MIXED_HISTORY_STARVED',peer,part,observed.last_history_hold)
                            assert observed.claim_history_send(token,page), ('C11_MIXED_HISTORY_GRANT_FAILED',peer,part,observed.last_history_hold)
                            right=left
                    assert observed.history_costs==(56,112) and observed.costs[1]>144
                    print('C11_MIXED_SYNTHETIC_HISTORY_ACCOUNTED_BEFORE_REAL_STRATEGY',flush=True)
        observed.set_scope=track_set_scope
        print('EXACT_BOOT_HEADER_OWNED_BEFORE_CURRENT_WORKER_OPTIONAL_BIND',flush=True)
        binding=learner.scheduler.isolated_history
        assert binding is not None and binding.engine.budget is learner.scheduler.queue.limiter
        assert binding.offers==0 and not binding.closed
        from fixture_async_quarter_owner import attach_quarter_fixture
        attach_quarter_fixture(learner.scheduler,valid)
        import owner_history_binding as installed_history
        assert Path(installed_history.__file__).parent==Path('/opt/c11_background_review')
        assert os.stat(installed_history.__file__).st_mode&0o777==0o444
        in_post_dispatch=[False]
        actual_obs=f.read
        actual_offer=learner.scheduler.offer_after_protection
        totals=[0,0]
        def observation():
            totals[0]+=1
            if in_post_dispatch[0]:totals[1]+=1
            try:
                return actual_obs()
            except Exception as exc:
                if custody_held:
                    allowed={'C11_BRIDGE_SOURCE_EXPIRED','C11_DOCKER_OBSERVER_CAPTURE_EXPIRED',
                         'C11_DOCKER_OBSERVER_CLASSIFICATION_UNKNOWN','C11_BINANCE_CLASSIFICATION_NOT_READY',
                         'C11_DOCKER_OBSERVER_STORE_UNAVAILABLE','C11_BRIDGE_FRAME_IDENTITY',
                         'C11_OBSERVER_OPENMARKET_LEASE','C11_OBSERVER_GENERATION_REWRITE',
                         'C11_CUSTODY_FIXTURE_OLD_PUBLICATION_OUTSIDE_LEASE'}
                    reason=str(exc)
                    print('C11_CUSTODY_READ_REFUSAL',reason if reason in allowed else 'OTHER_SOURCE_REFUSAL',
                          clock[0]-E,flush=True)
                raise
        def logged_offer(bot):
            x=actual_offer(bot)
            in_post_dispatch[0]=True
            return x
        f.read=observation
        learner.scheduler.offer_after_protection=logged_offer
        checked_projection=w.freqtrade._owned_exit_projection
        w.freqtrade._owned_exit_projection_cache=checked_projection()  # fixture prior-cycle exact flat projection, not substituted permissions
        def check_after_protection_only():
            assert in_post_dispatch[0], 'EXTRA_PROTECTED_PATH_SQL'
            return checked_projection()
        w.freqtrade._owned_exit_projection=check_after_protection_only
        assert w.freqtrade.strategy.process_only_new_candles is True
        atomic_probe=[]
        atomic_injected=[False]
        if intent_case.startswith('authority'):
            ready=learner.scheduler.adapter.ready
            original_authority=ready.authority
            checks=[]
            def fixture_authority(scope,now):
                truthful=original_authority(scope,now)
                if not atomic_injected[0]:return truthful
                assert truthful and policy.bars.db.in_transaction
                checks.append(1)
                return len(checks)!=(1 if intent_case=='authority_before' else 2)
            ready.authority=fixture_authority
        original_commit=policy.bars.record_owner_primary_batch
        if refusal:
          def fixture_atomic(symbol,batches,authority):
            from dataclasses import replace
            assert symbol=='STBLUSDT' and not atomic_probe
            atomic_probe.append(1)
            if intent_case in ('canonical','canonical_history'):
                width, rows=batches[-1 if intent_case=='canonical' else 0]
                row=rows[-1 if intent_case=='canonical' else -2]
                prior_received=row.received_ms if intent_case=='canonical' else E-1
                policy.bars.record(symbol,width,(replace(row,received_ms=prior_received,quote=row.quote+1.0),))
            elif intent_case=='busy':
                with sqlite3.connect('/c11-paper/causal-candles.sqlite') as lock:
                    lock.execute('BEGIN IMMEDIATE')
                    return original_commit(symbol,batches,authority)
            else:
                atomic_injected[0]=True
                try:return original_commit(symbol,batches,authority)
                finally:atomic_injected[0]=False
            return original_commit(symbol,batches,authority)
          policy.bars.record_owner_primary_batch=fixture_atomic
        if ready_basis_case:
            # Synthetic closed candles establish a complete admitted basis.
            # This is a routing test, not a performance or signal replay.
            from causal_bars import MINUTE, QUARTER
            from freqtrade.enums import CandleType
            from contextlib import closing
            clock[0]=E+2000
            start=E-260*QUARTER
            for symbol in ('STBLUSDT',MISSING):
                stop=E-MINUTE if terminal_gap_case and symbol=='STBLUSDT' else E
                bars=tuple(ClosedBar(t,t+MINUTE+1,4.,6.,3.,5. if t==E-MINUTE else 4.,1.,4.)
                           for t in range(start,stop,MINUTE))
                policy.bars.record(symbol,MINUTE,bars)
            from pandas import DataFrame
            legacy=(PAIR,'15m',CandleType.FUTURES)
            # A received wider backup can have a different price. Ready
            # 1m must win, without a cross-source comparison or veto.
            w.freqtrade._c11_trial_15m_fallback_cache=(
                {} if terminal_gap_case else {legacy:(start,E,DataFrame({'close':[999.]}))})
            # Execute the original Worker process; no fake DataProvider or
            # replacement refresh implementation. Physical replies are taped.
            for _ in range(3 if terminal_gap_case else 1):
                w.freqtrade.process()
                source=w.freqtrade._c11_trial_native_frame_sources
                if all(source.get((pair,'15m',CandleType.FUTURES))=='closed_1m_projection'
                       for pair in (PAIR,UNKNOWN_PAIR)):
                    break
                clock[0]+=5000
            assert legacy not in w.freqtrade._c11_trial_15m_fallback_cache
            assert all(source.get((pair,'15m',CandleType.FUTURES))=='closed_1m_projection'
                       for pair in (PAIR,UNKNOWN_PAIR)),source
            data=w.freqtrade.dataprovider.ohlcv(PAIR,'15m',candle_type=CandleType.FUTURES)
            assert len(data)>=260
            if terminal_gap_case:
                assert exact_requests==[('STBLUSDT','1m',1)],exact_requests
            else:
                assert float(data.close.iloc[-1])==5.
            assert all(tf=='1m' for _,tf,_ in exact_requests),exact_requests
            assert not Trade.get_trades().all()
            with closing(sqlite3.connect('file:/c11-paper/causal-candles.sqlite?mode=ro',uri=True)) as reader:
                count,=reader.execute('SELECT count(*) FROM candle WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<?',
                                      ('STBLUSDT',MINUTE,start,E)).fetchone()
                assert count==3900,count
                # This path proves persisted raw 1m plus the actual native
                # derived market view above. It must not rely on the old
                # parallel background writer to seed independent 15m rows.
                # Atomic derived persistence is asserted in the owner replay.
                last,=reader.execute('SELECT COUNT(*) FROM candle WHERE symbol=? AND width=? AND open_ms=?',
                                     ('STBLUSDT',MINUTE,E-MINUTE)).fetchone()
                assert last==1,last
            if terminal_gap_case:
                print('C11_TERMINAL_GAP_WORKER_ONLY_1M_AND_DURABLE',flush=True)
            else:
                print('C11_FULL_WORKER_READY_BASIS_NO_DIRECT_WIDE',len(exact_requests),flush=True)
            return
        import subprocess
        from concurrent.futures import ThreadPoolExecutor
        contention=os.environ.get('C11_CONTENTION')=='yes'
        # A deliberately stalled child before the first authenticated sample.
        # Its descriptor receives no page, no admission and never GO. This is
        # process-lifecycle contention only, not invented prior-market authority.
        cold=None
        if contention:
            with ThreadPoolExecutor(max_workers=1) as prepare:
                cold=prepare.submit(subprocess.Popen,[sys.executable,'-I','/opt/c11_background_review/prewarm_confined.py'],
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    close_fds=True,env={},cwd='/tmp',start_new_session=True).result(1)
            assert cold.stdout.readline().startswith(b'WARM_NO_AUTHORITY_CONFIRMED_ABI_')
            assert cold.poll() is None
        race_case=os.environ.get('C11_WARM_PRIMARY_RENEWAL_RACE')=='yes'
        missing_analysis_case=os.environ.get('C11_WARM_MISSING_ANALYSIS_CASE')=='yes'
        race_before=[]
        race_reads=[]
        race_verdicts=[]
        race_wires=[]
        mixed_pressure=os.environ.get('C11_MIXED_HISTORY_PRESSURE')=='yes'
        delayed_frames=[]
        delayed_clock=[]
        withheld=[]
        from warm_release_binding import WarmReleaseBinding
        exact_frame=WarmReleaseBinding.frame
        def frame_after_wait(binding,first):
            if first.pair==PAIR and not delayed_frames:
                assert binding.prepared is not None and binding.prepared[0] is first
                delayed_frames.append(first)
                delayed_clock.append(clock[0]-E)
                # Use the actual disposable native ledger and the exact
                # warm persist path. A second connection denies the write;
                # release it before the original owner's next cycle.
                with sqlite3.connect('/c11-paper/causal-candles.sqlite',timeout=0) as blocker:
                    blocker.execute('BEGIN IMMEDIATE')
                    try:
                        result=exact_frame(binding,first)
                        assert result==(), 'C11_LOCK_TEST_UNEXPECTEDLY_PERSISTED'
                    finally:
                        blocker.rollback()
                print('C11_MIXED_WARM_REAL_SQLITE_WRITE_HELD',flush=True)
                return result
            return exact_frame(binding,first)
        first_hold=None
        retained_rows=[]
        peer=None
        peer_checks=[]
        protection_negatives=[]
        def seed_held_peer():
            """Synthetic earlier paper fill; validate reconciliation with real ledgers."""
            from datetime import datetime,timezone
            from freqtrade.persistence import Order
            prior=E-900_000
            native_row,=policy.bars.range(MISSING,60_000,prior-60_000,prior,clock[0])
            px=native_row.close  # prior archive execution proxy, not a current mark
            held_book_price.append(Decimal(str(px))*Decimal('1.02'))
            quantity=round(10./px,3)
            assert quantity>0 and px>0
            opened=datetime.fromtimestamp((prior+1_000)/1000,timezone.utc)
            ref='dry_run_buy_CUSTODY_HELD_PEER'
            held=Trade(exchange='binance',pair=UNKNOWN_PAIR,base_currency=unknown_base,
                stake_currency='USDT',is_open=True,is_short=False,amount=quantity,
                stake_amount=quantity*px/5,open_rate=px,fee_open=.0005,fee_close=.0005,
                open_date=opened,stop_loss=.2*px,initial_stop_loss=.2*px,
                leverage=5.,funding_fees=0.,enter_tag='c11_primary')
            held.orders.append(Order(ft_order_side='buy',ft_pair=UNKNOWN_PAIR,ft_is_open=False,
                ft_amount=quantity,ft_price=px,order_id=ref,status='closed',symbol=UNKNOWN_PAIR,
                side='buy',order_type='market',price=px,average=px,amount=quantity,filled=quantity,
                remaining=0.,cost=quantity*px,order_date=opened,order_filled_date=opened))
            Trade.session.add(held)
            Trade.commit()
            with policy.slots.db:
                policy.slots.db.execute("INSERT INTO intents VALUES ('entry',?,?,?,?)",
                                        (UNKNOWN_PAIR,prior,quantity,ref))
                policy.slots.db.execute('INSERT INTO c11_slot_claim VALUES (?,?,?,?,NULL,NULL,NULL)',
                                        (UNKNOWN_PAIR,prior,MISSING,0))
                policy.slots.db.execute('INSERT INTO c11_paper_buy_receipt VALUES (?,?,?,?,?,?,?)',
                                        (UNKNOWN_PAIR,prior,ref,px,px,px,prior+1_000))
            assert policy.reconcile_restart(w.freqtrade) is True and policy.slots.owns(held), (
                'C11_CUSTODY_HELD_PEER_NOT_NATIVE_RECONCILED')
            return held

        @contextmanager
        def observe_held_peer():
            bot=w.freqtrade
            real_handle=bot.handle_trade
            def observed_handle(trade):
                result=real_handle(trade)
                if trade.id==peer.id and trade.pair==UNKNOWN_PAIR:
                    assert policy.slots.owns(trade) and not result, (
                        'C11_CUSTODY_PEER_NATIVE_PROTECTION_DID_NOT_PRESERVE_OWNED_POSITION')
                    peer_checks.append((clock[0],trade.id))
                return result
            with patch.object(bot,'handle_trade',side_effect=observed_handle):
                yield

        @contextmanager
        def observe_old_custody_ingress():
            sc=learner.scheduler
            original=sc._preserve_verified_warm_minutes
            offer=sc._offer_after_protection
            counts=[0,0]
            def observed_offer(bot):
                counts[0]+=1
                now=sc.wall()
                boundary,rows=sc.plan.entries()
                status=offer(bot)
                known={'HOLD_UNPROVEN_ORIGINAL_PLAN','HOLD_ORIGINAL_BOUNDARY_AUTHORITY',
                       'HOLD_STALE_PHYSICAL_DRAIN','HOLD_BOUNDARY_CAPTURE_NOT_ROTATED',
                       'HOLD_CAPTURE_REBIND_CONTENDED','HOLD_QUEUE_CONTENDED','OWNER_PUBLIC_PLAN_DRAINED'}
                latest=w.freqtrade.feed.latest_owner_observation
                print('C11_CUSTODY_OLD_RANK_COUNTS', len(latest),
                      sum(row.expires_ns>sc.plan.mono() for row in latest),flush=True)
                print('C11_CUSTODY_OLD_OFFER',status if status in known else 'UNRECOGNIZED_OFFER',
                    int(bot._owned_revisit_reconciled is True),int(bot._owned_revisit_protection_completed is True),
                    int(any(at==now and t==peer.id for at,t in peer_checks)),int(boundary==E),
                    len(rows),int(any(r.pair==PAIR and bot.observed_ranked(r) for r in rows)),
                    counts[1],flush=True)
                return status
            def witnessed():
                counts[1]+=1
                bot=w.freqtrade
                now=sc.wall()
                anchor=tuple((key,scope) for key,scope in sc.covers.items()
                             if scope.pair==PAIR and scope.end==E and key[1]==60_000)
                local=tuple((key,scope) for key,scope in anchor if key in sc.verified)
                original()
                exists=bool(policy.bars.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_closed_minute_custody'"
                    ).fetchone())
                print('C11_CUSTODY_OLD_INGRESS_COUNTS',
                      int(bot._owned_revisit_reconciled is True),
                      int(bot._owned_revisit_protection_completed is True),
                      int(any(at==now and t==peer.id for at,t in peer_checks)),
                      len(anchor),len(local),sum(scope in sc.warm.selected for _,scope in local),
                      sum(sc.plan.current(scope,now) for _,scope in local),
                      int(sc.commit_and_decide.remaining()>sc.adapter.ready.latency_budget),
                      int(exists),flush=True)
            with patch.object(sc,'_preserve_verified_warm_minutes',side_effect=witnessed), \
                    patch.object(sc,'_offer_after_protection',side_effect=observed_offer):
                yield
            print('C11_CUSTODY_OLD_HOOK_COUNTS',*counts,flush=True)

        @contextmanager
        def deny_unprotected_fresh_probe():
            sc=learner.scheduler
            real_advise=sc.advise_managed_after_protection
            def witnessed(bot):
                assert bot._owned_revisit_no_positions is not True, 'C11_CUSTODY_HELD_RAN_AS_FLAT'
                assert bot._owned_revisit_reconciled is True and bot._owned_revisit_protection_completed is True, (
                    'C11_CUSTODY_NATIVE_PROTECTION_PHASE_UNPROVED')
                assert any(at==clock[0] and trade_id==peer.id for at,trade_id in peer_checks), (
                    'C11_CUSTODY_NATIVE_PEER_HANDLER_DID_NOT_COMPLETE')
                with patch.object(bot,'_owned_revisit_protection_completed',False):
                    assert not sc.revisit_ready(first_hold,PAIR,E), 'C11_CUSTODY_UNPROTECTED_FRESH_REVISIT_ARMED'
                    assert not sc.has_visible_warm_minute(PAIR,E), 'C11_CUSTODY_UNPROTECTED_STAGED_DATA_VISIBLE'
                    assert not policy.bars.range('STBLUSDT',60_000,E-900_000,E,clock[0]), (
                        'C11_CUSTODY_UNPROTECTED_CANONICAL_ROWS_WRITTEN')
                    protection_negatives.append(clock[0])
                return real_advise(bot)
            with patch.object(sc,'advise_managed_after_protection',side_effect=witnessed):
                yield
        @contextmanager
        def production_verdict_pipe():
            # Exercise the same nonblocking stderr redactor as release_stage.
            # Only the fixture reader stands in for Docker's logging driver.
            from retained_diagnostic import redacted_fd2_only
            sys.stdout.flush()
            sys.stderr.flush()
            readfd,writefd=os.pipe()
            stdout,stderr=os.dup(1),os.dup(2)
            close=None
            try:
                os.dup2(writefd,2)
                os.close(writefd)
                _,close=redacted_fd2_only()
                yield
            finally:
                if close is not None:
                    close()
                os.dup2(stdout,1)
                os.dup2(stderr,2)
                os.close(stdout)
                os.close(stderr)
                with os.fdopen(readfd,'rb') as reader:
                    for line in reader:
                        retained_rows.append(json.loads(line))
        # Independent occupied control has time to execute existing real
        # position protection before the unchanged +26.715s publisher cutoff.
        # The exact incident clock remains the pre-existing flat case.
        held_old_offset=23_000
        cycle_count=3 if custody_case else 6
        for i in range(cycle_count):
          clock[0]=E+((2000,held_old_offset if custody_held else 26_428,31_462)[i]
                       if custody_case else 2000+5000*i)
          if custody_held and i==1:
            custody_stage('SEED_RECONCILED_HELD_PEER')
            peer=seed_held_peer()
          if custody_case and i==2:
            publication.late_fixture=first_hold.generation+1
            fresh=f.read()
            assert any(r.generation==publication.late_fixture and r.pair==PAIR for r in fresh)
            replay_verified_provider_cooldown(observed,clock[0])
            baseline_wires=sum(symbol=='STBLUSDT' for symbol,_,_ in exact_requests)
            baseline_request_offset=len(exact_requests)
            if custody_held:
                # A volatile DataProvider cache may or may not survive the
                # roster renewal. Always verify the cache-miss ordering: only
                # this flat candidate's raw 15m cache disappears. The original
                # held peer, analyzed frame, durable custody and prior HOLD
                # all remain genuine and unchanged.
                for k in tuple(w.freqtrade.exchange._klines):
                    if k[:2]==(PAIR,'15m'):
                        del w.freqtrade.exchange._klines[k]
          if i==0:
            prime_unknown(policy)
            from causal_bars import ClosedBar, FIVE, QUARTER
            for tf,width in (('5m',FIVE),):
                data=next(a for a in W['actual_public_receipts'] if a['timeframe']==tf)
                assert data['receive_ms']<=clock[0]
                prefix=tuple(ClosedBar(row[0],data['receive_ms'],*(float(row[j]) for j in (1,2,3,4,5,7)))
                    for row in data['raw_kline_rows'] if row[0]<(E-3*QUARTER if width==FIVE else E-QUARTER))
                policy.bars.record('STBLUSDT',width,prefix)
            assert policy.bars.range('STBLUSDT',900000,E-260*900000,E-900000,clock[0])==()
            assert policy.bars.range('STBLUSDT',FIVE,E-3*QUARTER,E-QUARTER,clock[0])==()
            # A legacy wide candle must not masquerade as any raw constituent.
            from causal_bars import MINUTE
            archived15=next(a for a in W['actual_public_receipts'] if a['timeframe']=='15m')
            row=next(r for r in archived15['raw_kline_rows'] if r[0]==E-QUARTER)
            assert archived15['receive_ms']<=clock[0]
            if custody_case:
                # This case starts with audited 15m history already
                # available; the intended pending old authority is the
                # original 1m, not a new async historical repair.
                first=E-260*QUARTER
                known=tuple(ClosedBar(r[0],archived15['receive_ms'],
                            *(float(r[j]) for j in (1,2,3,4,5,7)))
                            for r in archived15['raw_kline_rows'] if first<=r[0]<E-QUARTER)
                assert len(known)==259 and known[0].open_ms==first
                policy.bars.record('STBLUSDT',QUARTER,known)

            if divergent_fallback_case:
                # Prior independently received direct basis cannot veto the
                # later checked original 1m. Its timestamp remains pinned.
                row=list(row)
                value=Decimal(row[4])*Decimal('1.03')
                divergent_fallback.append((row[0],Decimal(row[4]),value))
                row[4]=str(value)
                row[2]=str(max(Decimal(row[2]),value))
            legacy=ClosedBar(row[0],archived15['receive_ms'],*(float(row[j]) for j in (1,2,3,4,5,7)))
            policy.bars.record('STBLUSDT',QUARTER,(legacy,))
            assert policy.bars.range('STBLUSDT',QUARTER,E-QUARTER,E,clock[0])==(legacy,)
            assert policy.bars.range('STBLUSDT',MINUTE,E-45*MINUTE,E,clock[0])==()
            if mixed_pressure:
                # Keep one earlier 5m bucket immutable while another older
                # missing bucket still demands the original 45-minute reply.
                archived=next(a for a in W['actual_public_receipts'] if a['timeframe']=='5m')
                at=E-25*MINUTE
                saved=next(row for row in archived['raw_kline_rows'] if row[0]==at)
                # Explicit synthetic prior receipt, already saved in the
                # previous audit epoch; do not use current wire clock here.
                old_seen=E-1000
                policy.bars.record('STBLUSDT',FIVE,(ClosedBar(at,old_seen,
                     *(float(saved[j]) for j in (1,2,3,4,5,7))),))
                original=next(a for a in W['actual_public_receipts'] if a['timeframe']=='1m')
                sample=next(row for row in original['raw_kline_rows'] if row[0]==at)
                old_overlap=ClosedBar(at,old_seen,*(float(sample[j]) for j in (1,2,3,4,5)),float(sample[7])+1.)
                policy.bars.record('STBLUSDT',MINUTE,(old_overlap,))
          if i==1:
            open_trades=Trade.get_open_trades()
            if custody_held:
                assert len(open_trades)==1 and open_trades[0].id==peer.id and policy.slots.owns(open_trades[0]), (
                    'C11_CUSTODY_EXPECTED_ONE_RECONCILED_PEER_BEFORE_PROTECTION')
                custody_stage('NATIVE_HELD_PEER_RECONCILED_BEFORE_PROTECTION')
            else:
                assert not open_trades, 'C11_CUSTODY_UNEXPECTED_OPEN_ENTRIES_IN_FLAT_CASE'
            if intent_case=='orphan_entry':
                from c11_native_paper_runner import EntryJournal
                assert EntryJournal.reserve(policy.slots,'entry',PAIR,E-900_000,1.0)
                # Keep exit projection current: proves refusal is from actual
                # false native reconcile, not a changed projection counter.
                w.freqtrade._owned_exit_projection_cache=checked_projection()
                assert w.freqtrade._owned_exit_projection_unchanged()
            elif intent_case=='orphan_exit':
                w.freqtrade.hard_guard.arm('archived-fixture-orphan','archived-fixture-trim',10,0,5,E)
                assert not w.freqtrade._owned_exit_projection_unchanged()
                assert w.freqtrade.hard_guard.db.execute('SELECT count(*) FROM hard').fetchone()[0]==1
          print('ORIGINAL_PAPERBOT_PROCESS_ENTER',i,clock[0],flush=True)
          in_post_dispatch[0]=False
          if missing_analysis_case and not withheld:
            dp=w.freqtrade.dataprovider
            store_analysis=dp._set_cached_df
            def without_candidate(pair,tf,*args,**kwargs):
                if pair==PAIR and tf=='15m':
                    withheld.append(1)
                    return
                return store_analysis(pair,tf,*args,**kwargs)
            with patch.object(dp,'_set_cached_df',side_effect=without_candidate):
                w.freqtrade.process()
            if withheld:
                assert dp.get_analyzed_dataframe(PAIR,'15m')[0].empty
                print('ACTUAL_ANALYZED_FRAME_MISSING',flush=True)
          elif race_case:
            # Advance the actual fixture publisher during the existing warm
            # callback: after durable commit, before the primary provider read.
            strategy=w.freqtrade.strategy
            original_candidate=f.candidate
            from entry_verdict_receipt import ACTIVE
            original_bars=policy.bars.inputs
            import native_entry_owner as owner_module
            original_publish=owner_module.publish
            def candidate_during_publication(pair):
                gate=getattr(w.freqtrade,'_c11_native_primary_handoff',None)
                if (pair==PAIR and ACTIVE.get() is not None and
                        getattr(gate,'renewal_scope',None) is not None and not race_before):
                    wrapper=w._c11_owned_scheduler
                    scheduler=getattr(wrapper,'active',wrapper).scheduler
                    durable=scheduler.warm.readable[(PAIR,'STBLUSDT',E)]
                    assert durable.durable_check() is True
                    race_before.append((gate.active.generation,durable))
                    race_wires.append(sum(s=='STBLUSDT' for s,_,_ in exact_requests))
                    publication.late_fixture=gate.active.generation+1
                    fresh=next(x for x in f.read() if x.pair==PAIR)
                    assert fresh.generation==publication.late_fixture and w.freqtrade.observed_ranked(fresh)
                return original_candidate(pair)
            def actual_bars(symbol,end,as_of,**kwargs):
                gate=getattr(w.freqtrade,'_c11_native_primary_handoff',None)
                if symbol=='STBLUSDT' and gate is not None and gate.active is not None and race_before:
                    race_reads.append((gate.active.generation,end,kwargs.get('primary'),kwargs.get('state')))
                return original_bars(symbol,end,as_of,**kwargs)
            def actual_verdict(pair,end,phase,reason,*args):
                if (pair,end,phase)==(PAIR,E,'primary'):
                    race_verdicts.append(reason)
                return original_publish(pair,end,phase,reason,*args)
            with patch.object(f,'candidate',side_effect=candidate_during_publication), \
                 patch.object(policy.bars,'inputs',side_effect=actual_bars), \
                 patch.object(owner_module,'publish',side_effect=actual_verdict):
                w.freqtrade.process()
                if i>=1:
                    strategy.analyze_pair(PAIR)
                    strategy.analyze_pair(PAIR)
          elif custody_case and i==2:
            custody_stage('RENEWED_NATIVE_PROCESS_AND_REDACTOR')
            from contextlib import ExitStack
            with ExitStack() as test_probes:
                test_probes.enter_context(production_verdict_pipe())
                if custody_held:
                    test_probes.enter_context(observe_held_peer())
                    test_probes.enter_context(deny_unprotected_fresh_probe())
                w.freqtrade.process()
                w.freqtrade.strategy.analyze_pair(PAIR)
                w.freqtrade.strategy.analyze_pair(PAIR)
          elif custody_case and i==1:
            def old_frame_not_released(binding,first):
                if first.pair==PAIR:
                    # Explicitly delay ordinary frame release in the fixture;
                    # custody and strategy remain real, with no fake decision.
                    return ()
                return exact_frame(binding,first)
            from contextlib import ExitStack
            with ExitStack() as test_probes:
                test_probes.enter_context(patch.object(WarmReleaseBinding,'frame',old_frame_not_released))
                if custody_held:
                    test_probes.enter_context(observe_held_peer())
                    test_probes.enter_context(observe_old_custody_ingress())
                w.freqtrade.process()
            custody_stage('OLD_PROTECTED_CUSTODY_CHECK')
            assert not any(a[1:]==(PAIR,'ORIGINAL_NATIVE_CALLBACK') for a in advice), (
                'C11_CUSTODY_OLD_UNEXPECTED_NATIVE_CALLBACK')
            table=policy.bars.db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_closed_minute_custody'"
                ).fetchone()
            assert table is not None, 'C11_CUSTODY_OLD_VALIDATED_CAPTURE_NOT_PRESERVED'
            row=policy.bars.db.execute('SELECT observed FROM native_closed_minute_custody WHERE symbol=? AND boundary=?',
                                      ('STBLUSDT',E)).fetchone()
            assert row==(clock[0],), 'C11_PACKAGED_OLD_PROTECTED_CAPTURE_NOT_STAGED'
            assert policy.bars.range('STBLUSDT',60000,E-900000,E,clock[0])==()
          elif mixed_pressure and not delayed_frames:
            with patch.object(WarmReleaseBinding,'frame',frame_after_wait):
                w.freqtrade.process()
            if delayed_frames:
                lane=w.freqtrade.strategy._c11_native_entry_owner
                assert lane.holds.get(PAIR) is delayed_frames[0] and (PAIR,E) not in lane.spent
                assert not any((pair,status)==(PAIR,'ORIGINAL_NATIVE_CALLBACK') for _,pair,status in advice)
                held=delayed_frames[0]
                scheduler=w._c11_owned_scheduler
                scheduler=getattr(getattr(scheduler,'active',scheduler),'scheduler')
                row=scheduler.first_gate.rows.get((held.generation,held.symbol),{})
                recorded=row.get('atomic_refusals',{}).get('ATOMIC_SQLITE_BUSY')
                elapsed=delayed_clock[0]
                assert recorded and recorded[:2]==[elapsed,elapsed] and recorded[2]>=1, (
                    'C11_WARM_SQLITE_BUSY_REASON_MISSING', 'warm atomic write',
                    'ATOMIC_SQLITE_BUSY at first attempted durable frame', row.get('atomic_refusals',{}))
                print('C11_MIXED_WARM_ATOMIC_SQLITE_BUSY_RECORDED',flush=True)
          else:
            w.freqtrade.process()
          if i==1:
            assert w.freqtrade._owned_revisit_no_positions is (not custody_held and intent_case not in ('orphan_entry','orphan_exit'))
            assert w.freqtrade._owned_revisit_reconciled is (intent_case!='orphan_entry')
            print('EXACT_RECONCILED_FLAT_PROTECTION_SCOPE',intent_case,w.freqtrade._owned_revisit_no_positions,
                  w.freqtrade._owned_revisit_reconciled,flush=True)
          if i==0:
            assert loader.status=={MISSING:'NOT_YET_SEEDED','STBLUSDT':'PRIOR_CURSOR_DURABLY_REGISTERED_ONLY'},loader.status
            st=RpdState.restore(policy.bars.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',('STBLUSDT',)).fetchone()[0])
            assert st.next_open==E-21*300000
            print('NATIVE_WORKER_AUTO_INVOKED_DURABLE_PRIOR_BINDING',loader.status,flush=True)
          assert w.freqtrade.strategy.process_only_new_candles is True
          x=w.freqtrade.dataprovider.get_analyzed_dataframe(PAIR,'15m')[0]
          owner=w._c11_owned_scheduler
          active=getattr(owner,'active',owner)
          sc=getattr(active,'scheduler',None)
          print('ORIGINAL_PAPERBOT_PROCESS_COMPLETED',i,clock[0],len(x),getattr(sc,'marker',None),
                len(sc.queue.inflight) if sc else None, len(sc.covers) if sc else None,flush=True)
          if sc:
            if i==0 and custody_case:
                lane=w.freqtrade.strategy._c11_native_entry_owner
                first_hold=lane.holds.get(PAIR)
                custody_stage('NATIVE_FIRST_HOLD_CHECK')
                assert first_hold is not None and first_hold.end==E, 'C11_CUSTODY_NATIVE_FIRST_HOLD_MISSING'
            elif i==0:
                # Isolate the later-first-analyzer scenario. The previous
                # unscoped fixture analysis is not this scenario's first attempt.
                lane=w.freqtrade.strategy._c11_native_entry_owner
                lane.holds.pop(PAIR,None)
                lane.spent.discard((PAIR,E))
                x=w.freqtrade.dataprovider.get_analyzed_dataframe(PAIR,'15m')[0]
                lane.advise(w.freqtrade.strategy,lambda frame,_meta:frame,x,{'pair':PAIR})
                # In the new async route the genuine fallback can still be in
                # transit at the first attempt. This does not allow a callback.
                expected_hold=('HOLD_UNPROVEN_ANALYZED_FRAME' if missing_analysis_case or x.empty
                               else 'HOLD_NATIVE_MINUTE_NOT_COMMITTED')
                assert (2000,PAIR,expected_hold) in advice,advice
                first_hold=lane.holds.get(PAIR)
                print('DELAYED_MINUTE_FIRST_ANALYSIS_HELD',flush=True)
            elif first_hold is None and missing_analysis_case:
                first_hold=w.freqtrade.strategy._c11_native_entry_owner.holds.get(PAIR)
            for x in sc.adapter.capture.records.values():
                print('ACTUAL_OWNER_CAPTURE_GRADE',x['timeframe'],x['capture_grade'],x['reported_http'],len(x['raw_kline_rows']),flush=True)
            print('PROVEN',[(r.ticket.lane,len(r.raw))for r in sc.adapter._proven.values()],flush=True)
            if i==1:print('STRATEGY_SAME_CANDLE_OPTION',w.freqtrade.strategy.process_only_new_candles,flush=True)
          if i<cycle_count-1: w._sleep(w._throttle_secs)
        if custody_case:
            custody_stage('RENEWED_NATIVE_CALLBACK_CHECK')
            assert [a for a in advice if a[1:]==(PAIR,'ORIGINAL_NATIVE_CALLBACK')]==[(31462,PAIR,'ORIGINAL_NATIVE_CALLBACK')], (
                'C11_CUSTODY_ORIGINAL_NATIVE_CALLBACK_COUNT',advice)
            extra=sum(symbol=='STBLUSDT' for symbol,_,_ in exact_requests)-baseline_wires
            if extra:
                changed=tuple(tf for symbol,tf,_ in exact_requests[baseline_request_offset:] if symbol=='STBLUSDT')
                assert len(changed)==extra, 'C11_CUSTODY_INCONSISTENT_WIRE_RECEIPT'
                # Aggregate only the allowlisted timeframes of the fixed fixture.
                kind_counts=tuple(changed.count(tf) for tf in ('1m','5m','15m'))
                print('C11_CUSTODY_FRESH_EXTRA_WIRE_COUNTS',extra,*kind_counts,flush=True)
            assert extra==0, 'C11_CUSTODY_RENEWED_WIRE_NOT_ZERO'
            analyzed,_=w.freqtrade.dataprovider.get_analyzed_dataframe(PAIR,'15m')
            assert not analyzed.empty and int(analyzed.iloc[-1]['date'].timestamp()*1000)==E-900000
            canonical=policy.bars.range('STBLUSDT',900000,E-900000,E,clock[0])
            assert len(canonical)==1 and float(analyzed.iloc[-1]['close'])==canonical[0].close
            assert (PAIR,E) in sc.warm.claimed
            if custody_held:
                (remaining,)=Trade.get_trades().all()
                assert remaining.id==peer.id and remaining.pair==UNKNOWN_PAIR and remaining.is_open
                assert len(remaining.orders)==1 and policy.slots.owns(remaining)
                assert (E+held_old_offset,peer.id) in peer_checks and (E+31_462,peer.id) in peer_checks
                assert held_book_receipts, 'C11_CUSTODY_HELD_PEER_PUBLIC_PROTECTION_OBSERVATION_MISSING'
                assert protection_negatives==[E+31_462], 'C11_CUSTODY_WITHHELD_HELD_PROTECTION_NOT_PROBED'
                print('C11_CUSTODY_HELD_PEER_NATIVE_PROTECTION_THEN_ONE_FRESH_CALLBACK',flush=True)
            else:
                assert not Trade.get_trades().all()
            from entry_verdict_receipt import accepted_verdict_event
            decisions=[event for event in retained_rows if (
                event.get('schema'),event.get('symbol'),event.get('end_ms'),event.get('phase'),event.get('route')
                )==('c11-entry-verdict-v1','STBLUSDT',E,'primary','c11_primary')]
            assert len(decisions)==1 and accepted_verdict_event(decisions[0]) and (
                decisions[0]['reason'] in ('NO_PRIMARY_SIGNAL','PRIMARY_SIGNAL_ONLY')), (
                'C11_CUSTODY_RETAINED_NATIVE_DECISION_RECEIPT_MISSING_OR_NON_STRATEGY_DENIAL')
            print('C11_CUSTODY_PRODUCTION_REDACTOR_READBACK', decisions[0]['symbol'],
                  decisions[0]['end_ms'],1,decisions[0]['reason'],'retained_fd2',flush=True)
            print('C11_CUSTODY_ORIGINAL_NATIVE_CALLBACK_AND_CANONICAL_FRAME_NO_WIRE',flush=True)
            return
        if race_case:
            print('C11_RENEWAL_RACE_COUNTS',len(race_before),len(race_reads),len(race_verdicts),flush=True)
            print('C11_RENEWAL_RACE_LAST_STAGE',
                  len([v for v in advice if v[1:]==(PAIR,'ORIGINAL_NATIVE_CALLBACK')]),
                  int((PAIR,E) in sc.warm.claimed),len(sc.warm.readable),flush=True)
            assert len(race_before)==1 and len(race_reads)==1, 'C11_PACKAGED_RENEWAL_RACE_NEEDED_ONE_NATIVE_READ'
            old,durable=race_before[0]
            generation,end,primary,state=race_reads[0]
            assert generation==old+1 and end==E and primary is durable.primary and state is durable.closed, (
                'C11_PACKAGED_RENEWAL_RACE_CHANGED_THE_INPUT')
            assert len(race_verdicts)==2 and race_verdicts[0]=='NATIVE_HANDOFF_GENERATION_CHANGED', (
                'C11_PACKAGED_RENEWAL_RACE_WRONG_OUTCOME_COUNT')
            assert (PAIR,E) in sc.warm.claimed and not Trade.get_trades().all()
            assert sum(s=='STBLUSDT' for s,_,_ in exact_requests)==race_wires[0], 'C11_PACKAGED_RENEWAL_RACE_REISSUED_WIRE'
            assert w.freqtrade.policy.slots.db.execute('SELECT count(*) FROM c11_paper_buy_precommit').fetchone()==(0,)
            print('C11_PACKAGED_WARM_RENEWAL_RACE_ONE_READ_NO_NEW_WIRE_OR_INTENT',flush=True)
            return
        if (PAIR,E) not in sc.warm.claimed:
            observed=sorted({status for _,pair,status in advice if pair==PAIR
                             and status in ('HOLD_NATIVE_RPD_LINEAGE','HOLD_ANALYZER_NOT_DURABLE_NATIVE_FRAME',
                                            'HOLD_NATIVE_MINUTE_NOT_COMMITTED','HOLD_NOT_READY')})
            statuses={'HOLD_NATIVE_RPD_LINEAGE':'C11_NATIVE_RPD_LINEAGE_HELD',
                      'HOLD_ANALYZER_NOT_DURABLE_NATIVE_FRAME':'C11_ANALYZER_FRAME_HELD',
                      'HOLD_NATIVE_MINUTE_NOT_COMMITTED':'C11_NATIVE_MINUTE_NOT_COMMITTED',
                      'HOLD_NOT_READY':'C11_ORIGINAL_NOT_READY'}
            actual=set()
            for (_g,symbol),states in sc.first_gate.rows.items():
                if symbol=='STBLUSDT':
                    actual.update('C11_'+k for k in states['atomic_refusals'])
                    actual.update('C11_'+k for k in states['atomic_phases'])
            raise AssertionError('C11_MIXED_NATIVE_CALLBACK_MISSING',
                                 *(statuses[k] for k in observed),*sorted(actual))
        assert len([a for a in advice if a[1:]==(PAIR,'ORIGINAL_NATIVE_CALLBACK')])==1,advice
        assert not any(a[1:]==(UNKNOWN_PAIR,'ORIGINAL_NATIVE_CALLBACK') for a in advice)
        # This runs the actual packaged owner/CCXT receipt and original
        # strategy, not a readiness time injected into the planning object.
        ready_clock=getattr(sc.plan,'verified_readiness_at',None)
        assert callable(ready_clock), 'C11_ORIGINAL_WORKER_DOES_NOT_RECORD_READY_CLOCK'
        _,still_ranked=sc.plan.entries()
        candidate=next(r for r in still_ranked if r.pair==PAIR)
        observed_ready=ready_clock(candidate,E,clock[0])
        assert type(observed_ready) is int and E<=observed_ready<=clock[0], (
            'C11_ORIGINAL_WARM_COMMIT_LACKS_VERIFIED_READINESS',observed_ready)
        assert ready_clock(candidate,E+900000,clock[0]) is None
        print('C11_ACTUAL_PACKAGED_WORKER_PRESERVES_VERIFIED_READABLE_AT',observed_ready,flush=True)
        assert not Trade.get_trades().all()
        assert [x for x in exact_requests if x[0]=='STBLUSDT' and x[1]=='1m']==[('STBLUSDT','1m',45)],exact_requests
        assert not any(x[0]=='STBLUSDT' and x[1]=='5m' for x in exact_requests),exact_requests
        backups=[x for x in exact_requests if x[1]=='15m']
        assert any(x[0]=='STBLUSDT' for x in backups) and all(0<x[2]<=260 for x in backups),backups
        from freqtrade.enums import CandleType
        sources=w.freqtrade._c11_trial_native_frame_sources
        assert sources[(PAIR,'15m',CandleType.FUTURES)]=='direct_15m_fallback',sources
        assert not any(k[1]=='5m' and v=='direct_15m_fallback' for k,v in sources.items())
        from causal_bars import MINUTE
        reader=sqlite3.connect('file:/c11-paper/causal-candles.sqlite?mode=ro',uri=True)
        try:
            stored=[r[0] for r in reader.execute(
                'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<? AND received_ms<=? ORDER BY open_ms',
                ('STBLUSDT',MINUTE,E-45*MINUTE,E,clock[0]))]
        finally:
            reader.close()
        assert stored==list(range(E-45*MINUTE,E,MINUTE)),('WARM_MINUTES_NOT_DURABLE',len(stored))
        assert policy.bars.db.execute('SELECT 1 FROM rpd_checkpoint WHERE symbol=?',(MISSING,)).fetchone() is None
        assert (MISSING,'15m',1) in exact_requests, 'C11_UNREADY_PEER_NOT_EXERCISED'
        (ready_at,)=tuple(t for t,pair,status in advice if (pair,status)==(PAIR,'ORIGINAL_NATIVE_CALLBACK'))
        assert 0<=ready_at<60_000, 'C11_UNREADY_PEER_DELAYED_SAME_CLOSE'
        if mixed_pressure:
            assert delayed_clock and delayed_clock[0]<ready_at<60_000, ('C11_COMBINED_REVISIT_CLOCK',ready_at,delayed_clock)
            assert policy.bars.range('STBLUSDT',MINUTE,old_overlap.open_ms,old_overlap.open_ms+MINUTE,clock[0])==(old_overlap,)
            held=delayed_frames[0]
            row=sc.first_gate.rows[(held.generation,held.symbol)]
            kept=row['atomic_phases'].get('ATOMIC_HISTORICAL_MINUTE_RETAINED')
            assert kept and kept[:2]==[ready_at,ready_at], ('C11_HISTORICAL_MINUTE_RETENTION_NOT_RECORDED',kept)
            print('C11_WARM_OVERLAP_OLD_BAR_AND_NEW_CALLBACK_BOTH_PRESERVED',flush=True)
            print('C11_COMBINED_HISTORY_PRESSURE_AND_SAME_CLOSE_REVISIT_PASS',flush=True)
        print('C11_UNREADY_PEER_DOES_NOT_DELAY_ORIGINAL_CALLBACK',ready_at,flush=True)
        print('C11_LEGACY_WIDE_DID_NOT_MASK_RAW_MINUTE_GAP',flush=True)
        if unicode_case:
            assert sum(x[0]==MISSING for x in exact_requests)>=1
            assert not any(x[0]=='ONUSDT' for x in exact_requests)
            print('C11_UNICODE_ORIGINAL_CONTRACT_IN_PROVIDER_AND_NATIVE_WIRE',flush=True)
        if missing_analysis_case:
            assert withheld, 'C11_ACTUAL_ANALYSIS_CACHE_WITHHOLDING_NOT_EXERCISED'
            print('C11_RAW_REFILL_AND_ORIGINAL_CALLBACK_WITH_MISSING_ANALYZED_CACHE',flush=True)
        if divergent_fallback_case:
            assert divergent_fallback and all(at==E-QUARTER and old!=new for at,old,new in divergent_fallback)
            archived_minute=next(x for x in W['actual_public_receipts'] if x['timeframe']=='1m')
            source_close=float(archived_minute['raw_kline_rows'][-1][4])
            actual=policy.bars.range('STBLUSDT',MINUTE,E-MINUTE,E,clock[0])
            assert len(actual)==1 and actual[0].close==source_close
            assert all(float(new)!=source_close for _,_,new in divergent_fallback)
            print('C11_DIVERGENT_FALLBACK_DID_NOT_BLOCK_ORIGINAL_DECISION',flush=True)
            # A callback receipt alone is not a completed native cache handoff.
            # Inspect the exact downstream Freqtrade cache used by create_trade.
            analyzed,_=w.freqtrade.dataprovider.get_analyzed_dataframe(PAIR,'15m')
            assert not analyzed.empty and int(analyzed.iloc[-1]['date'].timestamp()*1000)==E-QUARTER, (
                'C11_ORIGINAL_TERMINAL_ANALYSIS_NOT_CACHED_AFTER_DIVERGENCE')
            assert float(analyzed.iloc[-1]['close'])==source_close, (
                'C11_ORIGINAL_TERMINAL_ANALYSIS_NOT_CACHED_AFTER_DIVERGENCE')
            print('C11_ORIGINAL_TERMINAL_ANALYSIS_CACHED_FROM_VERIFIED_MINUTES',flush=True)
        if missing_analysis_case:
            lane=w.freqtrade.strategy._c11_native_entry_owner
            early=clock[0]-E+1
            assert first_hold is not None and E+early<first_hold.expires, 'C11_EXPECTED_EARLY_REFRESH_BEFORE_PREDECESSOR_EXPIRY'
            verify_renewed_scope_delivery(w,sc,first_hold,observed_ready,lane,f,publication,ready_clock,advice,early)
            if os.environ.get('C11_WARM_RENEWAL_SHARED_BUDGET')=='yes':
                verify_renewed_scope_delivery(w,sc,first_hold,observed_ready,lane,f,publication,ready_clock,advice,31_462)
            verify_renewed_scope_delivery(w,sc,first_hold,observed_ready,lane,f,publication,ready_clock,advice,62_000)
        print('NATIVE_FALLBACK_15M_WITH_DURABLE_1M_AND_ORIGINAL_CALLBACK',flush=True)
        print('PACKAGED_WARM_ROUTE_ORIGINAL_CALLBACK',json.dumps(exact_requests),flush=True)
        if paper_lifecycle_case:
            from paper_lifecycle_replay import prove_paper_lifecycle
            # The acquired tape was canonical before the synthetic known-positive
            # fixture was injected; preserve the original receipt in this test.
            prove_paper_lifecycle(w,policy,
                [(tf,s,E) for s,tf,_ in exact_requests],
                [(p,E,t) for _,p,t in advice],PAIR,E,clock,allow_native_simulation)
        return
        # Flush the terminal bucket through its normal no-plan call; no
        # optional send will be permitted outside the original 60s window.
        clock[0]=E+60000
        learner.scheduler.offer_after_protection(w.freqtrade)
        learner.scheduler.offer_after_protection(w.freqtrade)
        receipts=[json.loads(x) for x in terminal]
        gate={r['symbol']:r for r in receipts if r['schema']=='c11-gate-readback-v1'}
        for extra in (r for r in receipts if r['schema']=='c11-gate-detail-v1'):
            own=gate[extra['symbol']]
            assert (own['generation'],own['end_ms'])==(extra['generation'],extra['end_ms'])
            own[extra['kind']+'_ms']=extra['values']
        terminal=[x for x in terminal if json.loads(x)['schema']=='c11-owner-window-counters-v1']
        assert len(terminal)==1 and b'STBL' not in terminal[0]
        assert set(gate)=={'ONUSDT','STBLUSDT'}, gate
        assert gate['ONUSDT']['first_gate']=='NO_APPROVED_PRIOR_STATE' and gate['ONUSDT']['original_callbacks']==0,gate
        if incident:
            memo=gate['STBLUSDT']
            assert memo['original_callbacks']==0
            assert memo['valid_reply_lanes']==['15m','1m','5m'],memo
            assert 'NATIVE_ATOMIC_COMMIT' not in memo['transition_ms'],memo
            assert 'ATOMIC_NATIVE_ENTERED' not in memo.get('atomic_phase_ms',{}),memo
            assert 'NORM_XTF_BASE_VOLUME' in memo.get('normalization_refusal_ms',{}),memo
            assert not Trade.get_open_trades()
            print('EXACT_ORIGINAL_PAPERBOT_TYPED_XTF_HOLD_BEFORE_SQL_NO_CALLBACK',flush=True)
            return
        assert gate['STBLUSDT']['original_callbacks']==(0 if refusal else 1),gate
        assert gate['STBLUSDT']['valid_reply_lanes']==['15m','1m','5m'],gate
        assert 'NATIVE_REPLY_5M' in gate['STBLUSDT']['transition_ms']
        at_cb=7000 if intent_case not in ('orphan_entry','orphan_exit') else 12000
        transitions=gate['STBLUSDT']['transition_ms']
        if refusal:
            assert atomic_probe==[1] and 'NATIVE_ATOMIC_COMMIT' not in transitions and 'ORIGINAL_NATIVE_CALLBACK' not in transitions
            assert transitions['HOLD_NATIVE_COMMIT_REFUSED']==[at_cb,at_cb,1],gate
            assert gate['STBLUSDT']['atomic_refusal_ms']=={refusal:[at_cb,at_cb,1]},gate
        else:
            assert 'atomic_refusal_ms' not in gate['STBLUSDT']
            assert transitions['ORIGINAL_NATIVE_CALLBACK']==[at_cb,at_cb,1],gate
            assert transitions['NATIVE_ATOMIC_COMMIT']==[at_cb,at_cb,1],gate
        if pending is not None:
            assert policy.bars.range(rk,QUARTER,old.open_ms,old.open_ms+QUARTER,clock[0])==(old,)
            assert learner.scheduler.commit_and_decide.historical is not None
            print('INSTALLED_NATIVE_BRANCH_HISTORICAL_ROW_PRESERVED_FULL_ORIGINAL_CALLBACK',flush=True)
        if intent_case=='multilane':
            assert len(amendment)==1 and amendment[0].corrected_rpd().next_open==E
            for k,(old,_) in frozen_extra.items():
                assert policy.bars.range('STBLUSDT',k,old.open_ms,old.open_ms+k,clock[0])==(old,)
            print('FULL_NATIVE_PAPERBOT_MULTILANE_ORIGINAL_THREE_ROWS_PRESERVED',flush=True)
        if intent_case=='orphan_exit':
            assert not amendment
            print('FULL_NATIVE_PAPERBOT_PENDING_PROTECTION_BYPASS_ALTERNATE_VIEW',flush=True)
        assert sum(s=='STBLUSDT' and tf=='5m' for s,tf,_ in exact_requests)==1,exact_requests
        print('AUTHENTIC_OWNER_5M_SINGLE_WIRE_NO_SYNTHETIC_RECEIPT',flush=True)
        print('EXACT_RELEASE_GATE_PER_NAME_NO_WALLET',json.dumps(gate,sort_keys=True),flush=True)
        unknown=policy.bars.db.execute("select state from feature_status where symbol=? and feature='NW15_OBSERVATION_ONLY'",(MISSING,)).fetchone()
        assert unknown==('NO_SIGNAL',),unknown
        assert policy.bars.db.execute('select 1 from rpd_checkpoint where symbol=?',(MISSING,)).fetchone() is None
        post=policy.bars.rpd_progress('STBLUSDT',E,clock[0])
        assert post is not None and post.next_open==(E-21*300000 if refusal else E)
        print('NATIVE_IFR_PRIMARY_ORIGINAL_RPD_STATE_AT_END',post.next_open,flush=True)
        print('EXACT_MIXED_UNKNOWN_OBSERVATION_ONLY_NO_RPD',unknown,flush=True)
        report=json.loads(terminal[0])
        assert report['counters']['validated_lane']==3
        assert report['counters'].get('original_callback',0)==(0 if refusal else 1)
        assert report['counters'].get('original_full_commit',0)==(0 if refusal else 1)
        print('REDACTED_WINDOW_GATE_COUNTERS',json.dumps(report,sort_keys=True),flush=True)
        assert w.freqtrade.wallets.get_total(stake)==wallet_start
        with sqlite3.connect('file:/c11-paper/trades.c11.paper.sqlite?mode=ro',uri=True) as ledger:
            counts=tuple(ledger.execute('SELECT COUNT(*) FROM '+name).fetchone()[0] for name in ('trades','orders'))
        assert counts==(0,0)
        receipt=dict(intent_case=intent_case,branch=mode,actual_pair=PAIR,e=E,attempt_at_e_ms=at_cb,committed_at_e_ms=None if refusal else at_cb,callback_at_e_ms=None if refusal else at_cb,
          calls_by_symbol_tf_limit=sorted(exact_requests),balance_initial=wallet_start,
          balance_final=w.freqtrade.wallets.get_total(stake),trades=counts[0],orders=counts[1],
          atomic_refusal=refusal,callback_count=report['counters'].get('original_callback',0),native_commit_count=report['counters'].get('original_full_commit',0))
        print('C11_ARCHIVED_FULL_PAPERBOT_AB',json.dumps(receipt,sort_keys=True),flush=True)
        if cold:
            assert cold.poll() is None
            cold.kill();assert cold.wait(.5)==-9
            print('WHOLE_NATIVE_CALLBACK_WHILE_UNAUTHORIZED_PREWARM_BLOCKED',flush=True)
        assert binding.engine.runner.current is None and binding.engine.runner.preparing is None
        assert binding.offers>=3
        print('INSTALLED_OWNER_FACTORY_BOUND_ACTUAL_AFTER_PROTECTION',binding.offers,flush=True)
        clone=Path('/c11-paper/readonly-ancestor-shape.sqlite')
        with sqlite3.connect('file:/c11-paper/trades.c11.paper.sqlite?mode=ro',uri=True) as source:
            with sqlite3.connect(clone) as dest:source.backup(dest)
        h0=sha256(clone.read_bytes()).hexdigest()
        with sqlite3.connect(f'file:{clone}?mode=ro&immutable=1',uri=True) as ro:
            assert ro.execute('PRAGMA quick_check').fetchone()==('ok',)
            assert all(ro.execute('SELECT count(*) FROM '+name).fetchone()==(0,) for name in ('trades','orders'))
            try:ro.execute('CREATE TABLE must_not_write(x)')
            except sqlite3.OperationalError as e:assert 'readonly' in str(e).lower()
            else:raise AssertionError('SOURCE_CLONE_MUTABLE')
        assert sha256(clone.read_bytes()).hexdigest()==h0 and not clone.with_suffix('.sqlite-wal').exists()
        print('SAME_LEDGER_SCHEMA_DISPOSABLE_CLONE_READONLY_NO_WRITES',flush=True)
        actual=w.freqtrade.config['db_url']
        try:
            w.freqtrade.config['db_url']='sqlite:////c11-paper/not-canonical.sqlite'
            assert not loader.reviewed_store.current(policy.bars,GUARD_PATH)
        finally:w.freqtrade.config['db_url']=actual
        assert loader.reviewed_store.current(policy.bars,GUARD_PATH)
        # Disrupt only this disposable fixture mount so no real lock is affected.
        for n in ('c11-paper.writer.lock','trades.c11.paper.sqlite'):
            target=ROOT/n
            backup=ROOT/(n+'.EXACT-TEST-ORIGINAL')
            assert not backup.exists()
            target.rename(backup)
            try:
                with target.open('xb') as missing:missing.write(b'DISTRUST')
                assert not loader.reviewed_store.current(policy.bars,GUARD_PATH)
            finally:
                target.unlink()
                backup.rename(target)
        assert loader.reviewed_store.current(policy.bars,GUARD_PATH)
        print('ATTESTATION_REFUSES_RUNTIME_WRONG_DB_URL_AND_REPLACED_LOCK_OR_LEDGER',flush=True)
      finally:
        if pending is not None:
            pending.stop()
            if 'extratest' in locals():extratest.stop()
        w.exit()
        assert binding.closed and binding.engine.runner.closed
        print('INSTALLED_OWNER_TEARDOWN_CLOSED_HISTORY',flush=True)
        o.close()
        deactivate()
        assert loader.reviewed_store.current(policy.bars,GUARD_PATH) is False
        print('C11_REVOKED_AT_OUTER_LIFETIME_END',flush=True)
    assert len(rollover)==1 and rollover[0][0][0]>=1 and rollover[0][0][1]>=2,rollover
    assert rollover[0][1]==(((0,E-900_000),(1,1)),),rollover
    assert rollover[0][2][0]==E//60_000
    assert paths.count('/fapi/v1/exchangeInfo')==1 and totals[0]>0 and totals[1]==0,totals
    print('AUTHENTIC_OWNER_READS_NO_POST_DISPATCH_REFRESH',totals,flush=True)
    assert not Trade.get_open_trades()
    assert [a for a in advice if a[1]==PAIR]==[(2000,PAIR,'HOLD_NO_OWNED_SCOPE'),(at_cb,PAIR,'HOLD_NATIVE_COMMIT_REFUSED' if refusal else 'ORIGINAL_NATIVE_CALLBACK')],advice
    assert not any(pair==UNKNOWN_PAIR and status=='ORIGINAL_NATIVE_CALLBACK' for _,pair,status in advice),advice
clock=[E-120]
def caught_trace(f,event,arg):
    if event=='return' and f.f_code.co_name in ('claim_before_wire','transport_still_due','claim_send') and arg is False:
       z=f.f_locals; obj=z.get('self')
       bot=getattr(obj,'bot',None)
       j=z.get('j')
       print('CAUGHT_WIRE_PREDICATE',f.f_code.co_name,f.f_lineno,getattr(j,'tf',None),
         len(getattr(getattr(bot,'feed',None),'latest_owner_observation',())) if bot else None,
         len(z.get('live',())) if 'live' in z else None,flush=True)
    if event=='exception' and Path(f.f_code.co_filename).name in ('native_shadow_queue.py','public_meter.py','exclusive_transport.py'):
       k,v,_=arg
       if isinstance(v,(ValueError,AssertionError,AttributeError,TypeError)) and str(v):
          print('EXACT_CAUGHT',f.f_code.co_name,k.__name__,str(v)[:120],flush=True)
    return caught_trace
@contextmanager
def clock_scope():
    from contextlib import ExitStack
    from datetime import datetime,timezone
    for mod in ('freqtrade.strategy.interface','freqtrade.data.dataprovider','freqtrade.freqtradebot','freqtrade.exchange.exchange','freqtrade.util.datetime_helpers'):
        __import__(mod)
    n=lambda:datetime.fromtimestamp(clock[0]/1000,timezone.utc)
    with ExitStack() as x:
        units=[]
        for name,mod in list(sys.modules.items()):
            if name.startswith(('freqtrade.',)) and hasattr(mod,'dt_now') and callable(mod.dt_now):
                x.enter_context(patch.object(mod,'dt_now',n));units.append(name)
            origin=getattr(mod,'__file__','') or ''
            if origin.startswith(('/opt/c11_owned_modules/','/opt/c11_worker/','/trial/')) and callable(getattr(mod,'time_ns',None)):
                x.enter_context(patch.object(mod,'time_ns',lambda:clock[0]*1000000));units.append(name+':time_ns')
        print('CLOCK_ALIAS_TAPE',len(units),flush=True)
        yield

def recover_paper_after_process_exit(outer):
    """New process, reacquired paper lock, actual native Worker and exit."""
    from campaign_journal import CampaignJournal
    from tempfile import TemporaryDirectory
    from freqtrade.enums import ExitCheckTuple, ExitType
    from freqtrade.persistence import Order
    from freqtrade.persistence import trade_model
    from contextlib import ExitStack

    manifest=Path('/opt/c11_owned_modules/release_stage_runtime.json').read_bytes()
    assert sha256(manifest).hexdigest()==os.environ['C11_EXACT_FINAL_RUNTIME_SHA']
    assert json.loads(manifest)['release_enabled'] is False
    assert Path(native.__file__)==Path('/opt/c11_worker/native_worker.py')
    outer.check_locked()
    cfg=config_for(1000.0,[PAIR])
    ledger=ROOT/'trades.c11.paper.sqlite'
    policy=build_policy(ROOT)
    assert not policy.slots.recover_exact_paper_buy([]), 'C11_CRASH_RECOVERED_WITHOUT_DURABLE_FILL'
    original_pair,original_end,fill_clock=json.loads((ROOT/'restart-native-fill-clock.json').read_text())
    assert (original_pair,original_end)==(PAIR,E) and type(fill_clock) is int and E<fill_clock<E+60_000, (
        'C11_RESTART_PREEXIT_NATIVE_CLOCK_NOT_WITNESSED')
    clean=os.environ.get('C11_CI_DURABLE_FILL_RESTART')=='clean'
    before=json.loads((ROOT/'clean-handoff-fixture.json').read_text()) if clean else None
    if not clean:
        stage=TemporaryDirectory(prefix='paper-negative-')
        negative_path=Path(stage.name)/'intents.sqlite'
        with sqlite3.connect(negative_path) as copy:
            policy.slots.db.backup(copy)
            assert copy.execute("UPDATE c11_paper_buy_precommit SET reference='dry_run_buy_unrelated'").rowcount==1
        negative=CampaignJournal(negative_path)
    count=lambda side: Trade.session.query(Order).filter_by(ft_order_side=side).count()
    clock[0]=E+90_000

    # Preserve the native publication shape without activating the scheduler.
    feed=N(tracking_pairs=lambda:(PAIR,),ranked=lambda:())
    observer=N(binding=B)
    with ExitStack() as stack:
        for owner,name,value in (
            (requests.Session,'send',send),(aiohttp.ClientSession,'_request',async_send),
            (Exchange,'_load_async_markets',seed_public_exchange_markets),
            (Exchange,'check_time_offset',lambda _:None),
            (Binance,'fill_leverage_tiers',lambda _:None),
            (Binance,'ft_additional_exchange_init',lambda _:None),
            (C11PaperExchange,'create_order',test_create_order),
            (trade_model,'dt_ts',lambda *a,**kw: clock[0]),
        ):
            stack.enter_context(patch.object(owner,name,value))
        w=PaperWorker(cfg,policy,feed,observer)
        try:
            bot=w.freqtrade
            trade,=Trade.get_open_trades()
            assert bot.native_paper_exchange() and trade.pair==PAIR and count('buy')==1
            if clean:
                order,=trade.orders
                assert [trade.id,trade.pair,trade.amount,trade.open_rate,
                        trade.initial_stop_loss,order.order_id]==before, (
                        'C11_CLEAN_HANDOFF_POSITION_OR_STOP_CHANGED')
                assert not order.ft_is_open
                print('C11_CLEAN_HANDOFF_FRESH_WORKER_SAME_TRADE_AND_STOP',flush=True)
            else:
                assert not negative.reconcile([trade]) and not negative.owns(trade), (
                    'C11_CRASH_MISMATCHED_REFERENCE_RECOVERED')
                negative.db.close()
                stage.cleanup()
            assert bot.entry_journal.ready and bot.entry_journal.owns(trade), (
                'C11_CRASH_DURABLE_FILL_STOP_TRANSPORT_BLOCKED')
            receipt=bot.entry_journal.paper_buy_receipt(PAIR,E,trade.orders[0].order_id)
            assert receipt is not None and receipt[2:]==(trade.open_rate,fill_clock), (
                'C11_CRASH_EXACT_FILL_RECEIPT_NOT_RESTORED')
            assert bot.entry_journal.db.execute('SELECT count(*) FROM c11_paper_buy_precommit').fetchone()==(0,)
            assert not bot.entry_journal.allow(E,'STBLUSDT',1) and not bot.create_trade(PAIR) and count('buy')==1, (
                'C11_CRASH_DUPLICATE_NATIVE_BUY')
            stop=trade.initial_stop_loss
            # Fresh synthetic public depth below the existing hard stop.
            mark=round(stop*.999,6)
            assert 0<mark<stop
            market=bot.exchange.markets[PAIR]
            market['precision']['price']=.000001
            tier=dict(minNotional=0,maxNotional=1000000,maintenanceMarginRate=.005,
                      maxLeverage=20,maintAmt=0.)
            book=dict(symbol=PAIR,timestamp=clock[0],bids=[[mark,100000.]],asks=[[mark*1.0001,100000.]])
            with patch.dict(bot.exchange._leverage_tiers,{PAIR:[tier]}), \
                    patch.object(Exchange,'fetch_l2_order_book',return_value=book), \
                    patch.object(bot.exchange,'get_funding_fees',return_value=0.):
                allow_native_simulation[0]=True
                try:
                    accepted=bot.execute_trade_exit(trade,mark,ExitCheckTuple(ExitType.STOP_LOSS))
                finally:
                    allow_native_simulation[0]=False
            assert accepted, 'C11_CRASH_NATIVE_HARD_STOP_NOT_ACCEPTED'
            with sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True) as db:
                rows=db.execute("SELECT o.ft_order_side,o.status,o.filled,t.is_open,t.exit_reason "
                    "FROM orders o JOIN trades t ON t.id=o.ft_trade_id WHERE t.pair=? ORDER BY o.id",
                    (PAIR,)).fetchall()
            assert len(rows)==2 and rows[0][0]=='buy' and rows[1][0]=='sell' and all(
                state=='closed' and qty>0 and not opened and reason=='stop_loss'
                for _,state,qty,opened,reason in rows), (
                    'C11_CRASH_PROTECTIVE_SELL_NOT_PERSISTED')
            assert rows[0][2]==rows[1][2], 'C11_CRASH_PROTECTIVE_EXIT_QUANTITY_CHANGED'
            assert policy.reconcile_restart(bot)
            print('C11_PACKAGED_REOPENED_DURABLE_FILL_STOP_REACHES_NATIVE_TRANSPORT',flush=True)
            print('C11_PACKAGED_FRESH_PROCESS_EXACT_PROTECTIVE_SELL_PERSISTED',flush=True)
            if clean:
                print('C11_CLEAN_HANDOFF_SAME_POSITION_PROTECTIVE_SELL_PERSISTED',flush=True)
        finally:
            w.exit()


if __name__=='__main__':
    crash_phase=os.environ.get('C11_CI_PAPER_CRASH_PHASE')
    restart=os.environ.get('C11_CI_DURABLE_FILL_RESTART','no')
    if restart in ('yes','clean') and crash_phase is None:
        import subprocess
        argv=[sys.executable,'-B',__file__]
        first=subprocess.run(argv,env={**os.environ,'C11_CI_PAPER_CRASH_PHASE':'fill'})
        assert first.returncode==(0 if restart=='clean' else 97), 'C11_RESTART_FIRST_PHASE_NOT_COMPLETE'
        second=subprocess.run(argv,env={**os.environ,'C11_CI_PAPER_CRASH_PHASE':'recover'})
        sys.exit(second.returncode)
    import traceback,threading
    threading.settrace(caught_trace)
    try:
      with patch.object(time,'time_ns',lambda:clock[0]*1000000), patch.object(time,'time',lambda:clock[0]/1000), clock_scope():
        with PaperState() as outer:
          if crash_phase=='recover':
              recover_paper_after_process_exit(outer)
          else:
              main(outer)
    except BaseException as e:
      if custody_case:
          sites=[x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename==__file__]
          kinds={'SystemExit','OSError','RuntimeError','AssertionError','AttributeError','OperationalException',
                 'ValueError','KeyError','TypeError','UnboundLocalError','IndexError','FileNotFoundError','ImportError'}
          codes=sorted(set(re.findall(r'\bC11_[A-Z0-9_]{4,85}\b',str(e))))
          print('C11_CUSTODY_FAILURE',type(e).__name__ if type(e).__name__ in kinds else 'OtherFailure',
                sites[-1] if sites else 0,*codes[:4],flush=True)
      print('EXACT_HOLD',type(e).__name__,str(e)[:180],[(Path(x.filename).name,x.name,x.lineno) for x in traceback.extract_tb(e.__traceback__)][-12:],flush=True)
      raise
    finally:
      print('OFFLINE_PUBLIC_PATHS',paths,'replay_sink_network_none',flush=True)
