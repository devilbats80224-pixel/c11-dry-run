"""The parent separates scope loss from elapsed IPC; policy is unchanged."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

root = Path(__file__).parent / "source"
sys.path[:0] = [str(root / "c11_owned_modules"), str(root / "c11_worker"), str(root.parent.parent / "native_ccxt_projection")]
from shared_history_forwarder import SharedHistoryForwarder
from retained_page_schema import accepted_history_trace

end = 3_600_000
job = SimpleNamespace(symbol="JCTUSDT", generation=1, end=end, start=end-900_000, stop=end, n=15)

for authoritative, now, expected in (
    (False, 1.5, "SCOPE_INVALID_AT_READ"),
    (True, 2.0, "PARENT_DELIVERY_EXPIRED"),
    (False, 2.5, "SCOPE_AND_PARENT_DELIVERY_EXPIRED"),
):
    audits = []
    finishes = []
    def audit(j, stage, reason, **evidence):
        event = dict(schema="c11-shared-history-page-v1", symbol=j.symbol,
                     generation=j.generation, end_ms=j.end, at_ms=end+5000,
                     page_start_ms=j.start, page_end_ms=j.stop,
                     requested_rows=j.n, stage=stage, stage_reason=reason, **evidence)
        assert accepted_history_trace(event)
        audits.append(event)
    parent = SimpleNamespace(waiting={"t": (SimpleNamespace(authority=lambda _: authoritative),
                                           job, None, 2.0, end+4500)},
                             audit=audit, finish=lambda *a, **k: finishes.append((a,k)))
    with patch("shared_history_forwarder.monotonic", return_value=now):
        SharedHistoryForwarder.inbound(parent, dict(tag="t", status=200, used=1,
            rows=[None]*15, received=end+4700, wire_ms=end+4600))
    assert len(audits)==1 and audits[0]["stage_reason"]==expected, audits
    assert audits[0]["parent_delivery_margin_ms"]==round((2.0-now)*1000)
    assert finishes==[(("t",None),{"cancel":True})]
print("C11_PARENT_REJECTION_SPLIT_PASS")


def granted_closed_data_has_separate_receipt_authority():
    from admission_minute_job import MinuteHistoryJob
    expired_rank=False
    start=end-1_800_000
    stop=start+900_000
    history=MinuteHistoryJob("JCTUSDT",1,end,start,"a"*32,start,stop)
    rows=[[t,'100','104','99','101','10',t+60_000-1,'1000',5,'4','400','0']
          for t in range(start,stop,60_000)]
    lane=SimpleNamespace(authority=lambda _: expired_rank,
        receipt_authority=lambda candidate,granted: candidate is history and granted==end+4500)
    outcomes=[]
    grant=object()
    parent=SimpleNamespace(waiting={'t':(lane,history,grant,2.0,end+4500)},
        wall=lambda:end+5000,audit=lambda *_a,**_k:None,
        budget=SimpleNamespace(already_sent=lambda token:token is grant),
        finish=lambda *a,**k:outcomes.append((a,k)))
    with patch('shared_history_forwarder.monotonic',return_value=1.5):
        SharedHistoryForwarder.inbound(parent,dict(tag='t',status=200,used=1,
            rows=rows,received=end+4700,wire_ms=end+4600))
    assert outcomes==[(('t',(end+4500,end+4700,rows)),{})], (
        'C11_CLAMPED_RANK_LIFETIME_DISCARDS_ALREADY_GRANTED_CLOSED_DATA',outcomes)
    with patch('shared_history_forwarder.monotonic',return_value=1.5):
        subset=[rows[0],rows[4],rows[-1]]
        SharedHistoryForwarder.inbound(parent,dict(tag='t',status=200,used=1,
            rows=subset,received=end+4700,wire_ms=end+4600))
        assert outcomes[-1]==(('t',(end+4500,end+4700,subset)),{}), (
            'C11_ORDINARY_AUTHENTICATED_PARTIAL_RECEIPT_REJECTED',outcomes[-1])
        parent.budget.already_sent=lambda _token:False
        SharedHistoryForwarder.inbound(parent,dict(tag='t',status=200,used=1,
            rows=subset,received=end+4700,wire_ms=end+4600))
        assert outcomes[-1]==(('t',None),{'cancel':True})
    # No still-current rank means an ungranted request may not start on wire.
    parent.waiting['t']=(lane,history,None,2.0,None)
    with patch('shared_history_forwarder.monotonic',return_value=1.5):
        SharedHistoryForwarder.inbound(parent,dict(ready='t',abi=3))
    assert outcomes[-1]==(('t',None),{'cancel':True})


granted_closed_data_has_separate_receipt_authority()


def original_primary_read_reports_exact_changed_identity():
    from entry_verdict_receipt import ACTIVE
    from primary_coverage_gate import NativePrimaryEvidence, NativePrimaryHandoff, native_primary_read
    pair = "EVAA/USDT:USDT"
    sym = "EVAAUSDT"
    observed_at = end + 7290
    previous = SimpleNamespace(symbol=sym, generation=7362)
    next_row = SimpleNamespace(symbol=sym, generation=7363)
    primary = ((), (), "proof-bound")
    state = object()
    event = NativePrimaryEvidence(pair, sym, 7362, end, end+7268, end+7422, "frame", primary, state)
    gate = NativePrimaryHandoff(wall=lambda: observed_at,
        original_scope=lambda c, e, t: c is previous and e is event and t == observed_at,
        frame_sha=lambda *_: "frame")
    trace = [None]
    token = ACTIVE.set(trace)
    try:
        with gate.committed(event):
            assert gate.resolve(pair, previous, end) == (primary, state)
            actual = native_primary_read(gate, None, None, pair, next_row, end, (), None)
            assert actual == (None, None), 'C11_CHANGED_GENERATION_MUST_NOT_READ_OLD_EVIDENCE'
            if trace[0] != 'NATIVE_HANDOFF_GENERATION_CHANGED':
                import os
                msg = ('C11_PRIMARY_HANDOFF_GENERATION_RACE_UNEXPLAINED: stage=primary_crossing '
                       'expected=old sealed rank refused with typed newer-generation reason; '
                       f'actual={trace[0]!r} with no classified handoff failure')
                if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
                    with Path(summary).open('a', encoding='utf-8') as out:
                        out.write(msg + '\n')
                raise AssertionError(msg)
    finally:
        ACTIVE.reset(token)
    print('C11_PRIMARY_HANDOFF_GENERATION_RACE_EXPLAINED_WITHOUT_STALE_INPUT')


original_primary_read_reports_exact_changed_identity()

def reviewed_history_exclusion_is_explained_at_intake():
    from decimal import Decimal
    from entry_feed import EntryFeed, Ranked
    # Isolate market metadata; this CI step does not install pandas/Freqtrade.
    market_adapter = SimpleNamespace(market=None)
    with patch.dict(sys.modules, {'native_candles': SimpleNamespace(NativeCandles=market_adapter)}):
        from current_history import CurrentHistory

    clock = 2_000_000_000
    gen = 7290
    feed = EntryFeed(None, gen)
    rows = [
        Ranked('SCOPED/USDT:USDT', 'SCOPEDUSDT', 1, Decimal('.22'), gen, 'fixture', clock+30_000_000),
        Ranked('CONTROL/USDT:USDT', 'CONTROLUSDT', 2, Decimal('.21'), gen, 'fixture', clock+30_000_000),
        Ranked('LOW/USDT:USDT', 'LOWUSDT', 3, Decimal('.19'), gen, 'fixture', clock+30_000_000),
    ]
    bot = SimpleNamespace(feed=feed)
    tap = CurrentHistory(bot, lambda: end+1000, lambda: clock, ('SCOPEDUSDT', 'LOWUSDT'))
    tap.cycle_stamp = 1
    evidence = []
    trace = SharedHistoryForwarder(None, lambda: end+1000,
                                   trace=lambda event: evidence.append(event) if accepted_history_trace(event) else None)
    tap.reviewed_gate = trace.gate

    def market(_bot, _pair, symbol):
        return {'info': dict(symbol=symbol, status='TRADING', contractType='PERPETUAL',
                             quoteAsset='USDT', marginAsset='USDT', onboardDate=600_000)}

    market_adapter.market = market
    with patch.object(EntryFeed, 'warmup_observation_since', return_value=rows):
        actual = tap.facts()
        assert [f.symbol for f in actual] == ['CONTROLUSDT'], 'C11_REVIEWED_HISTORY_EXCLUSION_LOST'
        assert tap.facts() == actual
    expected = [dict(schema='c11-primary-schedule-v1', end_ms=end, at_ms=end+1000,
                     reason='REVIEWED_HISTORY_EXCLUDED', symbol='SCOPEDUSDT', generation=gen)]
    if evidence != expected:
        import os
        msg = ('C11_REVIEWED_HISTORY_EXCLUSION_NOT_REPORTED: stage=history_intake '
               'expected=one sanitized SCOPED exclusion, no request or state write '
               f'actual={len(evidence)} exclusion events; exclusion remains enforced')
        if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
            with Path(summary).open('a', encoding='utf-8') as out:
                out.write(msg + '\n')
        raise AssertionError(msg)
    print('C11_REVIEWED_HISTORY_EXCLUSION_EXPLAINED_AT_INTAKE')


reviewed_history_exclusion_is_explained_at_intake()
