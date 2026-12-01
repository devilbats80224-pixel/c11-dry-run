"""Pin the original backtest OI clock independent of an active feed lease."""
from decimal import Decimal
from closed_oi_value import ClosedOiValue, DAY, FIVE, OiFact

symbol='LYNUSDT'
# Preserved public OI magnitudes from the verified historical LYN NW5
# decision tape. A fixture receipt before E is not proof of live availability.
E=1793578200000
p=E-FIVE
anchor=p-DAY
initial=[
    OiFact(symbol,p,p+10,'11400154.9832400000000000'),
    OiFact(symbol,anchor,anchor+10,'8174948.7552000000000000'),
    # Challenge exact-grid alignment: latest is not the original E−5m input.
    OiFact(symbol,E,E,'1'),
]
x=ClosedOiValue(symbol,E,initial)
assert x.ratio(E).quantize(Decimal('.000001'))==Decimal('.394523'), (
    f'C11_ARCHIVED_LYN_OI expected=0.394523 actual={x.ratio(E)}')
assert x.episode(E) is None, 'C11_NO_PRIOR_NEGATIVE_MUST_NOT_INVENT_ONSET'
assert ClosedOiValue(symbol,E,[*initial[1:],OiFact(symbol,p,E+1,initial[0].value)]).ratio(E) is None, (
    'C11_FUTURE_RECEIPT_MUST_NOT_BECOME_PAST_OI')
assert ClosedOiValue(symbol,E,[*initial,OiFact(symbol,p,E, '100')]).ratio(E) is None, (
    'C11_CONFLICTING_EXACT_OI_MUST_REMAIN_UNKNOWN')

# Same length and coverage as the live 5m path would calculate: rates
# use a strict previous-negative boundary and consume exact 5m clocks.
start=E-FIVE*3
tape=[]
for j, val in enumerate(('119.99999999999999','120','150','121','130')):
    stamp=start+(j-1)*FIVE
    tape.extend((OiFact(symbol,stamp-DAY,stamp-DAY,'100'),OiFact(symbol,stamp,stamp,val)))
recent=ClosedOiValue(symbol,E,tape)
assert recent.ratio(start)==Decimal('.1999999999999999'), 'C11_OI_DECIMAL_BELOW_THRESHOLD'
assert recent.ratio(start+FIVE)==Decimal('.20'), 'C11_OI_DECIMAL_THRESHOLD_INCLUSIVE'
assert recent.episode(E)==start+FIVE, f'C11_EXACT_IN_BAND_ONSET expected={start+FIVE} actual={recent.episode(E)}'
gap=[v for v in tape if v.period_end!=start+FIVE]
assert ClosedOiValue(symbol,E,gap).episode(E) is None, 'C11_OI_GAP_MUST_NOT_INVENT_ONSET'
print('C11_ORIGINAL_OI_VALUE_CLOCK_PASS')

# The public Binance endpoint supplies both contract quantity and USD value.
# A fresh HTTP receipt must attach its actual observation time to either row.
import closed_oi_value
import json

decode = getattr(closed_oi_value, 'decode_binance_oi_value', None)
assert callable(decode), 'C11_PUBLIC_OI_USD_RECEIPT_DECODER_MISSING'
rows = [
    {'symbol': symbol, 'timestamp': anchor, 'sumOpenInterest': '1',
     'sumOpenInterestValue': initial[1].value},
    {'symbol': symbol, 'timestamp': p, 'sumOpenInterest': '1',
     'sumOpenInterestValue': initial[0].value},
]
wire = json.dumps(rows).encode()
decode_wire = lambda raw, seen, start=anchor, end=p: decode(symbol, start, end, seen, raw)
facts = decode_wire(wire, E)
assert len(facts)==2 and all(f.seen_at==E for f in facts), 'C11_OI_MUST_USE_LOCAL_RECEIPT_TIME'
assert ClosedOiValue(symbol,E,facts).ratio(E).quantize(Decimal('.000001'))==Decimal('.394523'), (
    'C11_OI_WIRE_MUST_USE_USD_VALUE_NOT_CONTRACT_QUANTITY')
assert ClosedOiValue(symbol,E-1,facts).ratio(E-1) is None
assert ClosedOiValue(symbol,E,decode_wire(wire,E+10)).ratio(E) is None, (
    'C11_OI_AGGREGATE_DOES_NOT_PROVE_EARLIER_OBSERVATION')

negatives=[
    ([rows[0], {**rows[1], 'symbol':'BTCUSDT'}], anchor, p, E),
    ([rows[0], {**rows[1], 'timestamp':p+1}], anchor, p+FIVE, E),
    ([rows[0], {**rows[1], 'timestamp':E+FIVE}], anchor, E+FIVE, E),
    ([rows[1]], anchor, p-FIVE, E),
    ([rows[0], {**rows[1], 'sumOpenInterestValue':'NaN'}], anchor, p, E),
    ([rows[0], {k:v for k,v in rows[1].items() if k!='sumOpenInterestValue'}], anchor, p, E),
    ([*rows,{**rows[1], 'sumOpenInterestValue':'100'}], anchor, p, E),
]
for invalid, start, end, seen in negatives:
    try:
        decode_wire(json.dumps(invalid).encode(), seen, start, end)
    except ValueError:
        continue
    raise AssertionError('C11_UNVERIFIED_BINANCE_USD_OI_RECEIPT_ACCEPTED')
print('C11_PUBLIC_OI_USD_RECEIPT_PASS')

# Use the same store module resolved by the production Docker observer.
import tempfile
from pathlib import Path
from observer_host import store_module

store_type = store_module().ObserverStore
assert callable(getattr(store_type,'record_usd_oi',None)), 'C11_USD_OI_OBSERVER_SERIES_MISSING'
with tempfile.TemporaryDirectory() as tmp:
    db = Path(tmp)/'isolated-observer.sqlite'
    writer = store_type(db)
    assert writer.record_usd_oi(symbol,anchor,p,E-10,E,wire) is True
    assert writer.record_usd_oi(symbol,anchor,p,E-10,E,wire) is False, 'C11_OI_EXACT_RETRY_NOT_IDEMPOTENT'
    try:
        writer.record_usd_oi(symbol,anchor,p,E+1,E,wire)
    except ValueError:
        pass
    else:
        raise AssertionError('C11_OI_FUTURE_REQUEST_RECEIPT_ACCEPTED')
    revised = json.dumps([{**rows[1],'sumOpenInterestValue':'100'}]).encode()
    assert writer.record_usd_oi(symbol,p,p,E+1,E+10,revised) is True
    writer.db.close()
    reader = store_type.read_only(db)
    try:
        assert reader.usd_oi_as_of(symbol,anchor,p,E-1)==(), 'C11_OBSERVER_OI_FUTURE_SEEN'
        past = reader.usd_oi_as_of(symbol,anchor,p,E)
        assert ClosedOiValue(symbol,E,past).ratio(E).quantize(Decimal('.000001'))==Decimal('.394523')
        now = reader.usd_oi_as_of(symbol,anchor,p,E+10)
        assert ClosedOiValue(symbol,E+10,now).ratio(E) is None, 'C11_OBSERVER_OI_CONFLICT_HIDDEN'
        assert ClosedOiValue(symbol,E,reader.usd_oi_as_of(symbol,anchor,p,E)).ratio(E) is not None, (
            'C11_OBSERVER_OI_LATER_CONFLICT_REWROTE_PAST')
    finally:
        reader.db.close()
print('C11_USD_OI_OBSERVER_SERIES_PASS')

# Official USD-M OI has zero 1m weight but uses its own 1,000/5m IP pool.
# Missing candles or malformed query parameters cannot widen the wire scope.
from weight_catalog import classify_official
OI='https://fapi.binance.com/futures/data/openInterestHist'
query = f'symbol={symbol}&period=5m&startTime={anchor}&endTime={p}&limit=289'
dose=classify_official(OI+'?'+query)
assert (dose.weight_1m, getattr(dose,'oi_requests_5m',None), dose.funding_requests_5m)==(0,1,0), (
    'C11_PUBLIC_OI_DISTINCT_IP_POOL_MISSING')
for q in [query+'&symbol=BTCUSDT', query+'&timestamp=42', query.replace('5m','15m'),
          query.replace('limit=289','limit=501'), query.replace(f'endTime={p}',f'endTime={p+1}'),
          query.replace(f'startTime={anchor}',f'startTime={p+FIVE}'),
          query.replace('limit=289','limit=288')]:
    assert classify_official(OI+'?'+q).weight_1m is None, ('C11_OI_WIRE_SCOPE',q)
print('C11_PUBLIC_OI_DISTINCT_IP_POOL_PASS')

# The installed public pre-send meter, not the integer classifier alone,
# must debit OI separately and refuse a physical request at the documented limit.
from public_meter import PublicWire
from shared_native_budget import SharedNativeBudget
wall=[E]
budget=SharedNativeBudget(lambda:wall[0])
budget.set_scope(12,E)
budget.note_authoritative_ip_header(E,19,2400)
public=PublicWire(budget,lambda *_:None,lambda:wall[0],lambda:2400)
for _ in range(1000):
    public.before(OI+'?'+query,'GET',{},None)
assert not budget.unknown_incumbent and budget.meta==(E//60_000,19,2400) and budget.costs==(0,0), (
    'C11_PUBLIC_OI_METER_CONTAMINATES_NATIVE_LANE')
assert not budget.funding_5m, 'C11_OI_METER_MUST_NOT_DEBIT_FUNDING'
public.before(OI+'?'+query,'GET',{},None)
assert len(budget.oi_5m)==1001, 'C11_PUBLIC_OI_ESTIMATE_MUST_NOT_CANCEL_VALID_WIRE'
budget.optional_wire_fault(429,2000)
try:
    public.before(OI+'?'+query,'GET',{},None)
except RuntimeError as exc:
    assert str(exc)=='C11_PUBLIC_OI_IP_WIRE_PAUSED'
else:
    raise AssertionError('C11_PUBLIC_OI_VERIFIED_THROTTLE_IGNORED')
wall[0]+=300_000
public.before(OI+'?'+query,'GET',{},None)
print('C11_PUBLIC_OI_PREWIRE_POOL_PASS')

# Exercise the real installed guard, not a test lambda. Allow only the same
# exact typed historical public route, preserving rejection of credentials.
from public_only import check_request
from freqtrade.exceptions import OperationalException
try:
    check_request(OI+'?'+query,'GET',{},None)
except OperationalException as exc:
    raise AssertionError('C11_CANONICAL_OI_REFUSED_BY_INSTALLED_PUBLIC_GUARD') from exc
for url,method,headers,body in [
    (OI+'?'+query+'&signature=opaque','GET',{},None),
    (OI+'?'+query+'&symbol=BTCUSDT','GET',{},None),
    (OI+'?'+query,'GET',{'X-MBX-APIKEY':'not-a-credential'},None),
    (OI+'?'+query,'GET',{},b'x'),
    (OI+'?'+query,'POST',{},None),
    (OI.replace('fapi.binance.com','fapi.binance.com.invalid')+'?'+query,'GET',{},None),
]:
    try:
        check_request(url,method,headers,body)
    except OperationalException:
        continue
    raise AssertionError('C11_OI_GUARD_ACCEPTED_OUT_OF_SCOPE_REQUEST')
check_request('https://fapi.binance.com/fapi/v1/time','GET',{},None)
print('C11_ORIGINAL_OI_EXACT_PUBLIC_GUARD_PASS')

# Exact public receipt acquisition must record a real observation timestamp at
# the completion of the body and must never store wrong-path/non-200 receipts.
import importlib.util
assert importlib.util.find_spec('public_oi_receipt') is not None, 'C11_ORIGINAL_OI_PUBLIC_RECEIPT_ACQUISITION_MISSING'
from public_oi_receipt import fetch_and_record, OiRange
from requests import Response

market_time=[E+20]
market_budget=SharedNativeBudget(lambda:market_time[0])
calls=[]
def send_venue(prepared,**kwargs):
    assert prepared.url==OI+'?'+query and prepared.method=='GET'
    assert kwargs['verify'] is True and kwargs['allow_redirects'] is False
    assert 'Authorization' not in prepared.headers and 'X-MBX-APIKEY' not in prepared.headers
    assert len(market_budget.oi_5m)==len(calls)+1, 'C11_OI_SENT_BEFORE_OWNER_DEBIT'
    calls.append(prepared.url)
    response=Response()
    response.status_code=200
    response.url=prepared.url if len(calls)==1 else prepared.url+'&unexpected=1'
    response._content=wire
    response._content_consumed=True
    market_time[0]+=9
    return response

with tempfile.TemporaryDirectory() as tmp:
    db=Path(tmp)/'public-receipt.sqlite'
    writer=store_type(db)
    try:
        s=OiRange(symbol,anchor,p)
        assert fetch_and_record(s,wall=lambda:market_time[0],budget=market_budget,store=writer,send=send_venue) is True
        assert writer.usd_oi_as_of(symbol,anchor,p,E+28)==(), 'C11_PHYSICAL_WIRE_DATA_AVAILABLE_BEFORE_ARRIVAL'
        got=writer.usd_oi_as_of(symbol,anchor,p,E+29)
        assert len(got)==2 and all(x.seen_at==E+29 for x in got)
        assert fetch_and_record(s,wall=lambda:market_time[0],budget=market_budget,store=writer,send=send_venue) is False
        assert len(writer.usd_oi_as_of(symbol,anchor,p,E+38))==2
    finally:
        writer.db.close()
print('C11_ORIGINAL_OI_PUBLIC_RECEIPT_ACQUISITION_PASS')

# Plan the missing USD OI timestamps per symbol; no fill-budget conditions
# enter this pure planner and future observations do not satisfy past reads.
assert importlib.util.find_spec('oi_deficit') is not None, 'C11_ORIGINAL_OI_DYNAMIC_DEFICIT_PLANNER_MISSING'
from oi_deficit import missing_oi_at
spot=E-FIVE
base=spot-DAY
assert missing_oi_at(symbol,E,E,[])==(base,spot)
assert missing_oi_at(symbol,E,E,[OiFact(symbol,base,E,'100'),OiFact(symbol,spot,E+1,'120')])==(spot,)
assert missing_oi_at(symbol,E,E,[OiFact(symbol,base,E,'100'),OiFact(symbol,spot,E,'119')])==()
assert missing_oi_at(symbol,E,E,[OiFact(symbol,base,E,'100'),OiFact(symbol,spot,E,'120')])==(base-FIVE,spot-FIVE)
prior=[OiFact(symbol,base-FIVE,E,'100'),OiFact(symbol,spot-FIVE,E,'80')]
assert missing_oi_at(symbol,E,E,[OiFact(symbol,base,E,'100'),OiFact(symbol,spot,E,'120'),*prior])==()
assert missing_oi_at('BTCUSDT',E,E,[OiFact(symbol,base,E,'100')])==(base,spot)
print('C11_ORIGINAL_OI_DYNAMIC_DEFICIT_PLANNER_PASS')

# Fetch on a separate acquisition thread, but publish SQLite evidence only
# from the observer owner. The owner must not stamp the later drain time.
import public_oi_receipt
from concurrent.futures import ThreadPoolExecutor
from threading import get_ident
capture_only=getattr(public_oi_receipt,'fetch_receipt',None)
apply_receipt=getattr(public_oi_receipt,'apply_receipt',None)
assert callable(capture_only) and callable(apply_receipt), 'C11_ORIGINAL_OI_OWNER_RECEIPT_SPLIT_MISSING'
market_time[:]=[E+20]
calls.clear()
market_budget=SharedNativeBudget(lambda:market_time[0])
owner=get_ident()
with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as pool:
    writer=store_type(Path(tmp)/'owner-only.sqlite')
    try:
        def side_wire(*args,**kwargs):
            assert get_ident()!=owner
            return send_venue(*args,**kwargs)
        work=pool.submit(capture_only,OiRange(symbol,anchor,p),wall=lambda:market_time[0],
                         budget=market_budget,send=side_wire)
        proof=work.result(timeout=4)
        assert writer.usd_oi_as_of(symbol,anchor,p,E+99)==()
        market_time[0]+=50
        assert apply_receipt(proof,store=writer) is True
        assert not writer.usd_oi_as_of(symbol,anchor,p,E+28)
        assert len(writer.usd_oi_as_of(symbol,anchor,p,E+29))==2
        assert apply_receipt(proof,store=writer) is False, 'C11_OWNER_MUST_NOT_PUBLISH_DUPLICATE_RECEIPT'
    finally:
        writer.db.close()
print('C11_ORIGINAL_OI_OWNER_RECEIPT_SPLIT_PASS')

# More than one independent pending symbol can reach the wire, with no DB
# writes in workers. One failed read neither poisons peers nor marks itself done.
assert importlib.util.find_spec('public_oi_owner') is not None, 'C11_ORIGINAL_OI_PARALLEL_OWNER_LANE_MISSING'
from public_oi_owner import PublicOiOwner
from public_oi_receipt import OiReceipt
from threading import Barrier
gate=Barrier(2, timeout=4)
owner=get_ident()
scopes=(OiRange(symbol,anchor,p),OiRange('BTCUSDT',anchor,p))
attempts=[]
published=[]

def fetch_probe(scope):
    assert get_ident()!=owner
    attempts.append(scope)
    gate.wait()
    if scope.symbol=='BTCUSDT':
        return None
    return OiReceipt(scope,E+20,E+29,wire)

def apply_probe(receipt):
    assert get_ident()==owner and receipt.seen==E+29
    published.append(receipt.scope)
    return True

with ThreadPoolExecutor(2) as executor:
    lane=PublicOiOwner(executor=executor,fetch=fetch_probe,apply=apply_probe)
    pending=lane.offer(scopes)
    assert lane.offer(scopes)==() and len(pending)==2, 'C11_ORIGINAL_OI_DUPLICATE_OR_SERIAL_OFFER'
    for work in pending:
        try:
            work.result(timeout=6)
        except TimeoutError as err:
            raise AssertionError('C11_ORIGINAL_OI_PEER_NOT_DISPATCHED_IN_PARALLEL') from err
    assert set(attempts)==set(scopes) and published==[], 'C11_ORIGINAL_OI_WORKER_PUBLISHED'
    assert lane.drain()==(scopes[0],) and published==[scopes[0]]
    assert lane.drain()==() and lane.pending_count==0
    lane.close()
print('C11_ORIGINAL_OI_PARALLEL_OWNER_LANE_PASS')

# The acquisition adapter reads the exact ranked lease, independently of
# holding status and candle readiness. Each candidate gets its own deficit.
assert importlib.util.find_spec('public_oi_cycle') is not None, 'C11_ORIGINAL_OI_OWNER_CYCLE_NOT_CONNECTED'
from public_oi_cycle import PublicOiAcquisition
from types import SimpleNamespace

point=E-FIVE
older=point-DAY
at=[E+95]
current={
    symbol: SimpleNamespace(symbol=symbol,pair=symbol[:-4]+'/USDT:USDT',expires_ns=5_000_000),
    'BTCUSDT': SimpleNamespace(symbol='BTCUSDT',pair='BTC/USDT:USDT',expires_ns=5_000_000),
}
stale=SimpleNamespace(symbol='ETHUSDT',pair='ETH/USDT:USDT',expires_ns=800)
unproven=SimpleNamespace(symbol='SOLUSDT',pair='SOL/USDT:USDT',expires_ns=5_000_000)
offered=[]
steps=[]
def evidence(sym,start,end,as_of):
    assert 0<=end-start<500*FIVE and as_of==at[0]
    if sym==symbol and start<=older<=end:
        return (OiFact(sym,older,E,'100'),)
    if sym=='BTCUSDT' and start<=point<=end:
        return (OiFact(sym,point,E,'99'),)
    return ()

lane=SimpleNamespace(drain=lambda:steps.append('drain'),offer=lambda jobs:offered.extend(jobs),
                     close=lambda:steps.append('close'))
acquisition=PublicOiAcquisition(store=SimpleNamespace(usd_oi_as_of=evidence),lane=lane,
        wall=lambda:at[0],monotonic=lambda:1000,authorized=lambda row:current.get(row.symbol) is row)
acquisition.cycle((*current.values(),stale,unproven))
assert offered==[OiRange(symbol,point,point),OiRange('BTCUSDT',older,older)], (
    'C11_ORIGINAL_OI_OWNER_WRONG_EXACT_SYMBOL_DEFICIT', 'actual', offered)
acquisition.cycle(())
acquisition.close()
assert steps==['drain','drain','close'], 'C11_ORIGINAL_OI_RECEIPT_DRAIN_REQUIRES_LIVE_ROSTER'
print('C11_ORIGINAL_OI_RANKED_LEASE_CYCLE_PASS')

# Exercise the actual installed scheduler methods, not a fake cycle call.
# Candle warmup can hold the ordinary entry plan without suppressing OI
# acquisition, and a sibling history lane still runs before shutdown.
from unified_owner import UnifiedScheduler
scheduler=object.__new__(UnifiedScheduler)
phase=[]
roster=tuple(current.values())
bot=SimpleNamespace(feed=SimpleNamespace(latest_owner_observation=roster))
scheduler.worker=SimpleNamespace(freqtrade=bot)
scheduler._offer_after_protection=lambda b:phase.append(('strategy-lane',b)) or 'HOLD'
scheduler.isolated_history=SimpleNamespace(after_protection=lambda _:phase.append(('history',None)),
                                           close=lambda:phase.append(('history-close',None)))
scheduler.public_oi=SimpleNamespace(cycle=lambda rows:phase.append(('oi',tuple(rows))),
                                     close=lambda:phase.append(('oi-close',None)))
scheduler.queue=SimpleNamespace(stop_and_join=lambda:phase.append(('queue-close',None)))
scheduler._owner=lambda:None
scheduler.pending_roster={}
scheduler.covers={}
scheduler.tickets={}
scheduler.verified=set()
scheduler.retired=set()
scheduler.reconfirm=None
assert scheduler.offer_after_protection(bot)=='HOLD'
assert ('oi',roster) in phase, ('C11_PUBLIC_OI_NOT_BOUND_TO_NATIVE_OWNER_CYCLE', phase)
assert phase.index(('oi',roster))>phase.index(('strategy-lane',bot))
assert ('history',None) in phase
scheduler.stop_and_join()
assert ('oi-close',None) in phase, ('C11_PUBLIC_OI_NOT_CLOSED_WITH_NATIVE_OWNER',phase)
print('C11_ORIGINAL_OI_NATIVE_OWNER_HOOK_PASS')

# Verify the composition builder can construct the genuine wire/store lane
# with the same metering object and with the incumbent protection fence.
import public_oi_cycle
builder=getattr(public_oi_cycle,'make_public_oi_acquisition',None)
assert callable(builder), 'C11_PUBLIC_OI_COMPILED_TRANSPORT_BINDING_MISSING'
protection=[True]
sent=[]
observed=[E+20]
budget=SharedNativeBudget(lambda:observed[0])
lease=SimpleNamespace(symbol=symbol,pair='LYN/USDT:USDT',expires_ns=600000)
def bound_send(request,**kwargs):
    assert not protection[0] and len(budget.oi_5m)>=1
    from urllib.parse import parse_qs,urlsplit
    qs=parse_qs(urlsplit(request.url).query)
    assert kwargs['verify'] and not request.headers.get('Authorization')
    stamp=int(qs['endTime'][0])
    sent.append(stamp)
    reply=Response()
    reply.status_code=200
    reply.url=request.url
    reply._content=json.dumps([dict(symbol=symbol,timestamp=stamp,sumOpenInterestValue='100')]).encode()
    reply._content_consumed=True
    return reply

with tempfile.TemporaryDirectory() as tmp:
    writer=store_type(Path(tmp)/'owner-wire.sqlite')
    bound=builder(store=writer,wall=lambda:observed[0],monotonic=lambda:1000,budget=budget,
                  authorized=lambda row:row is lease,protection_due=lambda:protection[0],send=bound_send)
    try:
        tasks=bound.cycle((lease,))
        for task in tasks: task.result(timeout=4)
        assert not sent and not budget.oi_5m, 'C11_PUBLIC_OI_WIRE_BYPASSED_NATIVE_PROTECTION'
        bound.cycle(())
        protection[0]=False
        tasks=bound.cycle((lease,))
        for task in tasks: task.result(timeout=4)
        assert sorted(sent)==[anchor,p] and len(budget.oi_5m)==2
        assert writer.usd_oi_as_of(symbol,anchor,p,observed[0])==()
        bound.cycle(())
        assert len(writer.usd_oi_as_of(symbol,anchor,p,observed[0]))==2, 'C11_PUBLIC_OI_OWNER_STORE_NOT_UPDATED'
    finally:
        bound.close()
        writer.db.close()
print('C11_ORIGINAL_OI_COMPILED_TRANSPORT_BINDING_PASS')

# Drive installed_site_factory -> production compiled_factory with isolated
# exchange/scheduler dependencies. The actual default startup path must
# attach the OI service, not merely offer a builder that nothing invokes.
from unittest.mock import patch
import compiled_candidate_factory as factory
import installed_build_inputs as installed

built={}
def install_meter(worker,meter):
    built['meter']=meter
    def detach():pass
    detach.attest_current_sessions=lambda:True
    return detach

seeded_store=SimpleNamespace(usd_oi_as_of=lambda *args:(),record_usd_oi=lambda *args:True)
signed=SimpleNamespace(symbol=symbol,pair='LYN/USDT:USDT',expires_ns=10000,
                       generation=8,ratio=Decimal('.21'))
native_bot=SimpleNamespace(config={'dry_run':True},native_paper_exchange=lambda:True,
                 exchange=SimpleNamespace(_api=object()),
                 observed_ranked=lambda row:row is signed,
                 feed=SimpleNamespace(latest_owner_observation=(signed,)),
                 policy=SimpleNamespace(bars=object()),position_observer=SimpleNamespace(store=seeded_store))
worker=SimpleNamespace(freqtrade=native_bot)
fake=lambda *_a,**_k:None
inputs=factory.BuildInputs(lambda:E+20,lambda:1000,fake,fake,fake,install_meter,fake,
                          fake,lambda:False,lambda:1000,fake)
run_fixture=SimpleNamespace(warm=SimpleNamespace(),isolated_history=None,stop_and_join=fake,public_oi=None)
captured=[]
def receive_builder(**kw):
    captured.append(kw)
    return SimpleNamespace(close=fake)

with patch.object(installed,'installed_build_inputs',return_value=inputs), \
        patch.multiple(factory, ExclusiveUnsignedTransport=lambda **kw:SimpleNamespace(capture=None,stop_and_join=fake),
                       WorkerOwnedPublicQueue=fake,Ready=fake,StrictInitialReadyAdapter=fake,
                       NativePublisher=fake,OriginalReconfirm=fake,ReconfirmDispatch=fake,
                       OriginalCommitSite=fake,UnifiedScheduler=lambda **kw:run_fixture), \
        patch('historical_version.installed_catalog',return_value=None), \
        patch('public_oi_cycle.make_public_oi_acquisition',side_effect=receive_builder):
    bindings,_=installed.installed_site_factory('a'*64,fake)(worker)
    assert len(captured)==1 and bindings.scheduler.public_oi is not None, (
        'C11_PUBLIC_OI_DEFAULT_INSTALLED_FACTORY_DID_NOT_BIND',len(captured))
    actual=captured[0]
    assert actual['store'] is seeded_store and actual['authorized'](signed)
    assert actual['budget'] is built['meter'].budget
    assert actual['protection_due']()  # the original startup fence remains held
    bindings.scheduler.stop_and_join()
print('C11_ORIGINAL_OI_DEFAULT_INSTALLED_FACTORY_PASS')

# The full installed worker imports a different ObserverStore module than
# the host reader. Verify its real ownership/schema instead of a test double.
from native_position_observer import NativePositionObserver

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    ledger=root/'trades.c11.paper.sqlite'
    ledger.touch(mode=0o600)
    paper=NativePositionObserver(root,ledger)
    try:
        assert paper.store.record_usd_oi(symbol,anchor,p,E+20,E+29,wire)
        assert len(paper.store.usd_oi_as_of(symbol,anchor,p,E+29))==2
        assert paper.store.db.execute(
            'SELECT binding FROM source_bucket WHERE source=?', ('native-freqtrade-paper',)
        ).fetchone() is not None
        assert ledger.stat().st_size==0, 'C11_PUBLIC_OI_NATIVE_OBSERVER_TOUCHED_TRADE_LEDGER'
    finally:
        paper.store.db.close()
print('C11_ORIGINAL_OI_ACTUAL_NATIVE_OBSERVER_PASS')
