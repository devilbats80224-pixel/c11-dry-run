"""Use the installed retained prefix path on exact offline public LISTA minutes."""
from pathlib import Path
import sys
from types import SimpleNamespace as N

from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from lista_public_tape import CONFLICT_OPEN, END, START, read_grid

SYMBOL = 'LISTAUSDT'
CUTOFF = END - QUARTER
NOW = END + 68_000
# Fixture market metadata is deliberately older than the window. It is not
# presented as the venue's actual listing date or proof of original availability.
LISTING = START - 365 * 96 * QUARTER
fact = N(symbol=SYMBOL, pair='LISTA/USDT:USDT', origin=LISTING, boundary=END)
rows = read_grid(Path(sys.argv[1]))
by_open = {}
for row in rows:
    t = int(row[0])
    by_open[t] = ClosedBar(t, t + MINUTE, *(float(row[i]) for i in (1, 2, 3, 4, 5, 7)))
minutes = tuple(by_open[t] for t in range(CONFLICT_OPEN, CONFLICT_OPEN + QUARTER, MINUTE))
assert minutes[-1].close == 0.08689
# Only the two real different closes are under test; other fields describe
# the fixture candle, not purported unpublished observations.
old = ClosedBar(CONFLICT_OPEN, CONFLICT_OPEN + QUARTER, minutes[0].op,
                max(0.08686, *(x.high for x in minutes)),
                min(0.08686, *(x.low for x in minutes)), 0.08686,
                sum(x.volume for x in minutes), sum(x.quote for x in minutes))

store = CausalBars(':memory:')
AtrErCheckpoint(store)
owner = N(store=store, check_store=lambda: None,
          tap=N(current=lambda x: x is fact),
          cold_delivery_window=lambda: True, cold_delivery_allows=lambda x: x is fact)


def assert_original_strategy_current_clock(store):
    from datetime import datetime, timezone
    from decimal import Decimal
    from unittest.mock import patch
    from pandas import DataFrame, to_datetime
    from closed_minute_basis import project_closed_minutes
    from native_entry_owner import NativeEntryOwner
    from native_worker import PaperBot, config_for
    from primary_coverage_gate import NativePrimaryEvidence, NativePrimaryHandoff
    from standalone_policy import StandalonePolicy
    from Strategy import C11ManagedPaper

    pair = fact.pair
    time = [NOW]
    expiry = NOW + 60_000
    generation = 7
    candidate = N(symbol=SYMBOL, generation=generation, ratio=Decimal('.25'),
                  received_at=datetime.fromtimestamp((NOW - 1_000)/1000,timezone.utc).isoformat(),
                  expires_ns=1_000_000_000 + 60_000_000_000)
    assert store.range(SYMBOL, MINUTE, CUTOFF, END, NOW) == ()
    # The last quarter enters only after the archive-only reconstruction;
    # availability time is simulated, not the archive publication timestamp.
    from dataclasses import replace
    terminal = tuple(replace(by_open[t], received_ms=NOW) for t in range(CUTOFF, END, MINUTE))
    store.record(SYMBOL, MINUTE, terminal)
    five = project_closed_minutes(store, SYMBOL, FIVE, CUTOFF, END, NOW)
    store.record(SYMBOL, FIVE, five)
    state = store.rpd_progress(SYMBOL, END, NOW).closed()
    assert state.known and state.scope.end_ms == END
    primary = store.recent_primary(SYMBOL, END, NOW)
    selected = [r for r in primary[0] if r.open_ms == CONFLICT_OPEN]
    assert len(selected) == 1 and selected[0].close == 0.08689
    assert primary[2].status in ('NO_SIGNAL','NW15_PRIMARY_SIGNAL')
    event = NativePrimaryEvidence(pair,SYMBOL,generation,END,NOW,expiry,'a'*64,primary,state)
    seen = []
    handoff = NativePrimaryHandoff(wall=lambda:time[0], frame_sha=lambda _p,_e:'a'*64,
                original_scope=lambda c,e,t:c is candidate and e is event and t<expiry,
                verified_ready_at=lambda c,e,_t:NOW if c is candidate and e is event else None)
    policy = N(bars=store,slots=N(ready=True))
    policy.primary_inputs = lambda bot,p,c:StandalonePolicy.primary_inputs(policy,bot,p,c)
    bot = N(feed=N(candidate=lambda _p:candidate),observed_ranked=lambda c:c is candidate,
            policy=policy, config={'dry_run':True}, native_paper_exchange=lambda:True,
            _c11_native_primary_handoff=handoff)
    strategy = C11ManagedPaper(config_for(1000.0,[pair]))
    strategy.primary_inputs = lambda p:PaperBot.primary_inputs(bot,p)
    frame = DataFrame([dict(date=bar.open_ms,open=bar.op,high=bar.high,low=bar.low,
                           close=bar.close,volume=bar.volume) for bar in
                       project_closed_minutes(store,SYMBOL,QUARTER,CUTOFF,END,NOW)])
    frame['date']=to_datetime(frame['date'],unit='ms',utc=True)
    def replay_authority(p,e,frame_read,callback):
        assert (p,e)==(pair,END) and not frame_read().empty
        assert not seen, 'C11_LISTA_REPEATED_ORIGINAL_CALLBACK'
        seen.append((e,time[0]))
        return 'ORIGINAL_NATIVE_CALLBACK',callback()
    strategy._c11_native_entry_owner = NativeEntryOwner(trusted_owner_input=replay_authority,
                                                       record=lambda *_:None)
    with patch('time.time_ns',side_effect=lambda:time[0]*1_000_000), \
         patch('time.monotonic_ns',return_value=1_000_000_000), \
         patch('native_entry_owner.publish') as verdict:
        assert policy.primary_inputs(bot,pair,candidate) is None  # no durable owner handoff active
        from runpy import run_path
        cycle = run_path('/managed-position-cycle.py')['exercise']
        results=[]
        def actual_advice(symbol_pair):
            assert symbol_pair==pair
            with handoff.committed(event):
                results.append(strategy.advise_entry(frame,{'pair':pair}))
        cycle(3,expected_slots=0,pair=pair,boundary=END,now=NOW,actual_advice=actual_advice)
        result,=results
        with handoff.committed(event):
            assert seen==[(END,NOW)] and NOW>END+60_000
            terminal_verdict=verdict.call_args.args
            assert terminal_verdict[:3]==(pair,END,'primary')
            reason=terminal_verdict[3]
            assert reason in ('NO_PRIMARY_SIGNAL','RPD5_NOT_LONG_NONNEGATIVE','PRIMARY_SIGNAL_ONLY',
                              'NO_SIGNAL','WAIT_FOR_PULLBACK'), ('C11_LISTA_NATIVE_VERDICT',reason)
            assert not result.empty
            time[0]=expiry
            assert policy.primary_inputs(bot,pair,candidate) is None
            assert handoff.last_denial=='NATIVE_HANDOFF_EXPIRED'
        assert verdict.call_count==1
    print('C11_LISTA_ORIGINAL_STRATEGY_CALLBACK_AFTER_CLOSE_PLUS_60_ON_FIXTURE_AUTHORITY')
    print('C11_COMBINED_LISTA_REBUILT_JUDGED_ONCE_WITH_NATIVE_FULL_ACCOUNT')


def reject_network(*_):
    raise AssertionError('C11_LISTA_NATIVE_COLD_UNEXPECTED_EXTERNAL_FETCH')


lane = AutoColdAdmission(lambda: NOW, reject_network)
try:
    store.record(SYMBOL, MINUTE, tuple(by_open[t] for t in range(START, CUTOFF, MINUTE)))
    store.record(SYMBOL, QUARTER, (old,))
    assert store.segment(SYMBOL) is None, 'C11_LISTA_FIXTURE_NOT_BLANK'
    result = lane.offer_retained(owner, fact)
    assert result == 'AUTO_RETAINED_MINUTES_QUEUED', ('C11_LISTA_NATIVE_COLD_NOT_QUEUED', result)
    lane.tick(owner, prepare_only=True)
    source, prefix = lane.active[2].result(timeout=25)
    assert source.origin == START and prefix.rpd.next_open == CUTOFF
    assert {width for width, _ in prefix.atr} == {FIVE, QUARTER}
    derived = [bar for bar in prefix.quarters if bar.open_ms == CONFLICT_OPEN]
    assert len(derived) == 1 and derived[0].close == 0.08689
    lane.tick(owner, ready_only=True)
    proof = store.contract_segment(SYMBOL, LISTING, NOW)
    assert proof is not None and proof.open_ms == START, 'C11_LISTA_NATIVE_COLD_STATE_NOT_INSTALLED'
    assert store.range(SYMBOL, QUARTER, CONFLICT_OPEN, CONFLICT_OPEN + QUARTER, NOW) == (old,), (
        'C11_LISTA_OBSERVED_QUARTER_WAS_OVERWRITTEN')
    print('C11_LISTA_NATIVE_COLD_STATE_FROM_OFFICIAL_MINUTES_PRESERVES_OLD_QUARTER')
    assert_original_strategy_current_clock(store)
finally:
    lane.close()
    store.db.close()
