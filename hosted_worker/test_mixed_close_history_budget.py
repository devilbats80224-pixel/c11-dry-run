"""Exercise the installed shared meter with a reproducible mixed-close pressure tape."""
from collections import Counter
from types import SimpleNamespace

from primary_only_route import PrimaryMinuteJob
from retained_page_schema import accepted_history_trace
from shared_native_budget import SharedNativeBudget

E = 1795822200000
GENERATION = 1
SYMBOL = "SYNTHUSDT"
clock = E + 5000


def make_meter(costs=(0, 0), used=20):
    budget = SharedNativeBudget(lambda: clock)
    budget.set_scope(GENERATION, E)
    budget.costs = costs
    budget.note_authoritative_ip_header(clock, used, 2400)
    return budget


def page(k, weight=2):
    return SimpleNamespace(ticket=f"{k:032x}", generation=GENERATION, end=E, weight=weight)


def assert_reason(reason, meter):
    assert meter.try_reserve_history(page(1)) is None
    assert meter.last_history_hold == reason, (
        "C11_MIXED_CLOSE_BUDGET_REASON", reason, meter.last_history_hold
    )
    # Previously all three ceilings collapsed into one unhelpful token.
    for stage in ("RESERVE_REJECTED", "GRANT_REJECTED"):
        assert accepted_history_trace(dict(
            schema="c11-shared-history-page-v1", symbol=SYMBOL, end_ms=E,
            generation=GENERATION, page_start_ms=E-900000, page_end_ms=E,
            requested_rows=15, stage=stage, at_ms=clock, stage_reason=reason,
        )), (stage, reason)


def provider_receipt_only_admission():
    from public_meter import PublicWire

    tick=[clock]
    meter=SharedNativeBudget(lambda:tick[0])
    meter.set_scope(GENERATION,E)

    def direct(ticket):
        return SimpleNamespace(ticket=ticket, generation=GENERATION, end=E, weight=2,
                               native_task=None, expires=E+60_000)

    def typed(ticket):
        return PrimaryMinuteJob(SYMBOL,GENERATION,E,E+60_000,E-900_000,E,ticket)

    # Shared accounting may be partial, saturated-looking or stale.
    # None of these observations are an actual provider refusal.
    before=direct("ac"*16)
    assert meter.try_reserve(before) is not None, (
        "C11_PREEMPTIVE_MISSING_HEADER_BLOCKED_VALID_MARKET_DATA",meter.last_reserve_status)
    meter.mark_unaccounted()
    meter.note_authoritative_ip_header(tick[0],2400,2400)
    ask=typed("ad"*16)
    token=meter.try_reserve_history(ask)
    assert token is not None, ("C11_PREEMPTIVE_ESTIMATE_BLOCKED_TYPED_MARKET_DATA",meter.last_history_hold)
    assert meter.claim_history_send(token,ask)
    assert meter.costs==(1,ask.weight) and meter.history_costs==(1,ask.weight)
    # Retain the daily caller ownership and clock, without guessing when the
    # rolling provider-side OI pool rejects requests.
    for _ in range(1001):
        meter.claim_public_oi_before_wire()
    assert len(meter.oi_5m)==1001

    endpoint='https://fapi.binance.com/fapi/v1/time'
    wire=PublicWire(meter,lambda *_:None,lambda:tick[0],lambda:2400)
    req=SimpleNamespace(url=endpoint,method='GET',headers={},body=None)
    limited=lambda code:SimpleNamespace(url=endpoint,status_code=code,history=[],
                                       headers={'Retry-After':'2'})
    # Confirm a reservation racing a real response cannot cross the fence.
    later=direct("ae"*16)
    reserved=meter.try_reserve(later)
    assert reserved is not None
    wire.wrap_sync_send(lambda *_args,**_kwargs:limited(503))(req,verify=True)
    changed=limited(429)
    changed.url=endpoint+'?wrong=1'
    wire.wrap_sync_send(lambda *_args,**_kwargs:changed)(req,verify=True)
    wire.wrap_sync_send(lambda *_args,**_kwargs:limited(429))(req,verify=False)
    assert meter.claim_send(reserved,later), 'C11_UNVERIFIED_PROVIDER_RATE_FALSE_PAUSE'
    racing=typed("af"*16)
    granted=meter.try_reserve_history(racing)
    assert granted is not None
    wire.wrap_sync_send(lambda *_args,**_kwargs:limited(429))(req,verify=True)
    assert not meter.claim_history_send(granted,racing)
    assert meter.last_history_hold=='HISTORY_BUDGET_PAUSED'
    tick[0]+=1999
    assert meter.try_reserve(direct("aa"*16)) is None
    tick[0]+=1
    assert meter.try_reserve(direct("aa"*16)) is not None
    wire.wrap_sync_send(lambda *_args,**_kwargs:limited(418))(req,verify=True)
    assert meter.try_reserve_history(typed("bb"*16)) is None
    tick[0]+=2000
    assert meter.try_reserve_history(typed("bb"*16)) is not None, 'C11_PROVIDER_418_EXPLICIT_RETRY_AFTER_IGNORED'
    assert meter.try_reserve(SimpleNamespace(**{**vars(direct("cc"*16)),"generation":GENERATION+1})) is None
    print("C11_SHARED_MARKET_ACCOUNTING_OBSERVES_UNTIL_VERIFIED_PROVIDER_REFUSAL")


provider_receipt_only_admission()

def main():
    near=make_meter(used=2399)
    t=near.try_reserve_history(page(1))
    assert t is not None and near.claim_history_send(t,page(1))
    paused = make_meter()
    paused.optional_wire_fault(429, 60000)
    assert_reason("HISTORY_BUDGET_PAUSED", paused)

    # The mix is deliberately synthetic; it is not a claim about which
    # particular ceiling the production run hit.
    meter = make_meter((28, 70))
    counts = Counter()
    for i in range(1, 57):  # seven cold candidates, eight pages each
        job = page(i)
        token = meter.try_reserve_history(job)
        if token is None:
            counts[meter.last_history_hold] += 1
        else:
            assert meter.claim_history_send(token, job)
            counts["SENT"] += 1
    assert counts == {"SENT": 56}, counts
    assert meter.costs == (84, 182)
    assert meter.last_reserve_status is None

    meter = make_meter((70, 141),used=2397)
    ticket = page(57)
    token = meter.try_reserve_history(ticket)
    assert token is not None
    meter.account_incumbent_before_wire(2)
    assert meter.claim_history_send(token, ticket)
    assert meter.last_history_hold is None
    assert meter.costs == (72, 145)
    # Seven fully cold candidates (eight exact pages each) sharing the
    # actual IP meter with native requests. Data-only preservation must not
    # eat the direct request cap or extend any signal's lease.
    meter = make_meter((28, 70))
    for sym in range(7):
        right = E
        for k in range(8):
            minutes = 495 if k < 7 else 435
            left = right - minutes * 60_000
            job = PrimaryMinuteJob(f"SYNTH{sym}USDT", GENERATION, E, E+60_000, left, right,
                                   f"{100 + sym * 8 + k:032x}")
            assert job.valid(clock)
            token = meter.try_reserve_history(job)
            assert token is not None, ("C11_DATA_ONLY_REPLAY_STARVED", sym, k, meter.last_history_hold)
            assert not meter.claim_send(token, job), "HISTORY_TOKEN_CANNOT_ENTER_DIRECT_LANE"
            assert meter.claim_history_send(token, job)
            right = left
        assert right == E - 260 * 900_000
    assert meter.costs == (84, 182) and meter.history_costs == (56, 112)
    direct = SimpleNamespace(native_task=None, ticket="f"*32, deadline=E+60_000, weight=2,
                             generation=GENERATION, end=E)
    native = meter.try_reserve(direct)
    assert native is not None and meter.claim_send(native, direct), "DATA_ONLY_USED_DIRECT_CAP"
    late = PrimaryMinuteJob("SYNTHUSDT", GENERATION, E, E+60_000,
                            E-900_000, E, "d"*32)
    assert meter.try_reserve_history(late) is not None
    meter.note_authoritative_ip_header(clock, 1190, 2400)
    another = PrimaryMinuteJob("SYNTHUSDT", GENERATION, E, E+60_000,
                               E-900_000, E, "e"*32)
    token=meter.try_reserve_history(another)
    assert token is not None, "C11_TYPED_REFILL_BLOCKED_BY_DIRECT_RESERVE"
    meter.note_authoritative_ip_header(clock, 2399, 2400)
    assert meter.claim_history_send(token, another)
    assert meter.last_history_hold is None
    print("C11_MIXED_CLOSE_PRESSURE_REASON_AND_GRANT_ACCOUNTING_PASS")



def refill_uses_measured_ip_headroom_not_a_static_reserve():
    meter=make_meter(used=2398)
    def job(index,symbol):
        return PrimaryMinuteJob(symbol,GENERATION,E,E+60_000,E-900_000,E,
                                f"{900+index:032x}")
    # The weight header is an observation, not a provider denial. Each
    # candidate can reserve under the same live scope before any response.
    a,b,c=(job(i,x) for i,x in enumerate(('FIRSTUSDT','SECONDUSDT','THIRDUSDT')))
    ta=meter.try_reserve_history(a)
    tb=meter.try_reserve_history(b)
    assert ta is not None and tb is not None,(
        'C11_FIXED_RESERVE_BLOCKS_REAL_IP_HEADROOM',meter.last_history_hold)
    tc=meter.try_reserve_history(c)
    assert tc is not None
    assert meter.claim_history_send(ta,a) and meter.claim_history_send(tb,b)
    meter.optional_wire_fault(429,90_000)
    assert not meter.claim_history_send(tc,c)
    assert meter.last_history_hold=='HISTORY_BUDGET_PAUSED'
    print('C11_DATA_REFILL_HONORS_ACTUAL_IP_HEADROOM_AND_BACKOFF')


def known_send_lost_response_does_not_freeze_other_candidates():
    from public_meter import PublicWire
    meter=make_meter(used=20)
    wire=PublicWire(meter,lambda *_:None,lambda:clock,lambda:2400)
    endpoint='https://fapi.binance.com/fapi/v1/time'
    prepared=SimpleNamespace(url=endpoint,method='GET',headers={},body=None)
    def lost_response(*args,**kwargs):
        raise TimeoutError('offline fixture: no response')
    try:
        wire.wrap_sync_send(lost_response)(prepared,verify=True)
    except TimeoutError:
        pass
    else:
        raise AssertionError('C11_KNOWN_DEBIT_FIXTURE_TIMEOUT_NOT_OBSERVED')
    exact=SimpleNamespace(url=endpoint,status_code=200,history=[],
                          headers={'X-MBX-USED-WEIGHT-1M':'30'})
    assert wire.wrap_sync_send(lambda *a,**k:exact)(prepared,verify=True) is exact
    assert meter.meta==(clock//60_000,30,2400)
    assert meter._unreflected(clock//60_000)==1, 'C11_LOST_WIRE_DEBIT_MUST_STILL_COUNT'
    direct=SimpleNamespace(native_task=None,ticket='ab'*16,deadline=E+60_000,
                           weight=2,generation=GENERATION,end=E)
    grant=meter.try_reserve(direct)
    assert grant is not None and meter.claim_send(grant,direct), (
        'C11_ACCOUNTED_OLD_TIMEOUT_FREEZES_CURRENT_CANDIDATES',meter.last_reserve_status)
    denied=make_meter(used=20)
    denied.account_incumbent_before_wire(None)
    denied.note_authoritative_ip_header(clock,30,2400)
    assert denied.unknown_incumbent and denied.try_reserve_history(page(1)) is not None
    meter.optional_wire_fault(429,60_000)
    assert_reason('HISTORY_BUDGET_PAUSED',meter)
    # Run the same causal path through CCXT's installed async transport wrapper.
    import asyncio
    async def async_case(verified):
        is_verified=lambda tls:tls is True
        async def timeout(*args,**kwargs):
            raise TimeoutError('offline fixture: async no response')
        async def delivered(*args,**kwargs):
            return exact
        local=make_meter()
        awire=PublicWire(local,lambda *_:None,lambda:clock,lambda:2400)
        try:
            await awire.wrap_async_request(timeout,is_verified,verified)('GET',endpoint)
        except TimeoutError:
            pass
        else:
            raise AssertionError('C11_ASYNC_TIMEOUT_NOT_OBSERVED')
        if not verified:
            assert local.unknown_incumbent and local.try_reserve_history(page(1)) is not None
            return
        assert await awire.wrap_async_request(delivered,is_verified,True)('GET',endpoint) is exact
        assert local.meta==(clock//60_000,30,2400)
        assert local._unreflected(clock//60_000)==1
        assert local.try_reserve_history(page(33)) is not None, (
            'C11_ASYNC_DEBITED_TIMEOUT_FREEZES_CURRENT_CANDIDATES',local.last_history_hold)
    asyncio.run(async_case(True))
    asyncio.run(async_case(False))
    print('C11_ACCOUNTED_TIMEOUT_RECOVERS_WITHOUT_WAIVING_UNKNOWN_OR_RATE_PAUSE')

refill_uses_measured_ip_headroom_not_a_static_reserve()
main()
known_send_lost_response_does_not_freeze_other_candidates()


def original_headroom_not_local_micro_budget():
    blocked=[]
    for costs,used,label in (((96,96),20,'96_CALLS'),((73,143),20,'144_WEIGHT'),
                             ((24,24),1175,'1200_FIXED_RESERVE')):
        meter=make_meter(costs,used)
        job=page(9001)
        token=meter.try_reserve_history(job)
        if token is None:
            blocked.append((label,used,2400,meter.last_history_hold))
        else:
            assert meter.claim_history_send(token,job)
    assert not blocked, ('C11_SAME_MINUTE_REAL_HEADROOM_BLOCKED_LOCALLY',blocked)
    print('C11_SHARED_NATIVE_REAL_HEADROOM_NO_FIXED_CUTOFFS',flush=True)


original_headroom_not_local_micro_budget()


def wire_receipt_does_not_double_count_or_settle_another_send():
    from contextvars import Context
    meter=make_meter(used=2396)
    a,b=page(9101),page(9102)
    ta=meter.try_reserve_history(a)
    tb=meter.try_reserve_history(b)
    separate=Context()
    assert separate.run(meter.claim_history_send,ta,a)
    assert meter.claim_history_send(tb,b)
    meter.note_authoritative_ip_header(clock,2398,2400,own_receipt=True)
    assert meter._unreflected(clock//60_000)==a.weight, 'C11_OTHER_PENDING_NOT_BILLED'
    assert meter.try_reserve_history(page(9103,1)) is not None
    separate.run(lambda:meter.note_authoritative_ip_header(clock,2400,2400,own_receipt=True))
    assert meter._unreflected(clock//60_000)==0
    assert meter.try_reserve_history(page(9104,1)) is not None
    meter=make_meter(used=2396)
    job=page(9105)
    token=meter.try_reserve_history(job)
    assert meter.claim_history_send(token,job)
    meter.note_authoritative_ip_header(clock,2398,2400,own_receipt=True)
    nxt=meter.try_reserve_history(page(9106))
    assert nxt is not None, 'C11_RECEIPTED_SAME_MINUTE_WIRE_DOUBLE_COUNTED'
    meter.release_if_never_sent(nxt)
    assert meter.try_reserve_history(page(9106)) is not None
    assert_reason('HISTORY_BUDGET_PAUSED',deny_418())


def deny_418():
    meter=make_meter()
    meter.optional_wire_fault(418,0)
    return meter


wire_receipt_does_not_double_count_or_settle_another_send()


def exact_original_transport_retains_more_than_96_approved_receipts():
    from capture import Capture,query_for
    from urllib.parse import urlencode
    # Exercise the installed capture wrapper with actual request binding
    # and a valid unknown-size roster. Only the network response is mocked.
    authority=Capture(E,lambda:clock,archive_shape=False)
    session=SimpleNamespace(send=lambda req,**_kw:SimpleNamespace(url=req.url,history=(),status_code=200))

    def source(task,rid):
        req=SimpleNamespace(method='GET',url='https://fapi.binance.com/fapi/v1/klines?'+urlencode(query_for(task)),
                            headers={},body=None)
        assert session.send(req,verify=True).status_code==200
        rows=[[E-60_000,'1','2','1','2','3',E-1,'4',5,'1','2','0']]
        return SimpleNamespace(task=task,request_id=rid,requested_ms=clock,received_ms=clock,http=200,rows=rows)
    endpoint=SimpleNamespace(api=SimpleNamespace(session=session),fetch=source)
    authority.install(endpoint,lambda:authority)
    for i in range(1,101):
        task=SimpleNamespace(tf='1m',symbol=f'SYNTH{i}USDT',end=E,request=clock,deadline=E+60_000,
                             generation=GENERATION,ticket=i,minute_limit=1)
        rid=f"{'a'*32}.{E}.{i}"
        endpoint.fetch(task,rid)
        assert authority.records[rid]['capture_grade']=='VALIDATED_ROWS'
    try:
        endpoint.fetch(task,rid)
    except ValueError as error:
        assert 'NON_UNIQUE' in str(error)
    else:
        raise AssertionError('C11_DUPLICATE_RECORDED_NATIVE_BODY')
    assert len(authority.records)==100
    # Existing signed archived export shape stays bounded and unchanged.
    archive=Capture(E,lambda:clock)
    payload=archive.payload([],clock,0)
    assert payload['declared_call_cap']==96 and payload['declared_weight_cap']==144
    print('C11_NATIVE_CAPTURE_ACCEPTS_100_UNIQUE_AUTHORIZED_RECEIPTS',flush=True)


exact_original_transport_retains_more_than_96_approved_receipts()
