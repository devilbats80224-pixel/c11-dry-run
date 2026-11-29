"""Installed warm path must not turn an atomic refusal into a silent pending state."""
from types import SimpleNamespace
from causal_bars import CausalBars, ClosedBar, MINUTE, FIVE, QUARTER
from warm_release_binding import WarmReleaseBinding

E = 1795824900000
SYMBOL = "SYNTHUSDT"
notes = []
store = CausalBars(":memory:")
sc = SimpleNamespace(adapter=SimpleNamespace(ready=SimpleNamespace(store=store)),
                     first_gate=SimpleNamespace(note=lambda *args: notes.append(args)),
                     wall=lambda: E + 7000)
scope = SimpleNamespace(generation=1, symbol=SYMBOL, end=E)
proof = object()
route = WarmReleaseBinding(sc)
route._current = lambda _scope: True


def bar(width, close):
    return ClosedBar(E-width, E, close, close, close, close, 1., 1.)


# A conflict on an already sealed wider candle must not erase that candle
# or leave the earlier-written 1m rows half committed.
store.record(SYMBOL, QUARTER, (bar(QUARTER, 2.),))
batches = ((MINUTE, (bar(MINUTE, 1.),)), (FIVE, (bar(FIVE, 1.),)),
           (QUARTER, (bar(QUARTER, 1.),)))
route.prepared = (proof, scope, object(), batches, False)
assert route.frame(proof) == ()
assert store.range(SYMBOL, QUARTER, E-QUARTER, E, E)[0].close == 2.
assert not store.range(SYMBOL, MINUTE, E-MINUTE, E, E)
assert not store.range(SYMBOL, FIVE, E-FIVE, E, E)
detail = {(n[2], n[3]) for n in notes}
assert ("atomic_refusal", "ATOMIC_CANONICAL_CONFLICT") in detail, "C11_WARM_ATOMIC_REFUSAL_NOT_RECORDED"
assert ("atomic_phase", "ATOMIC_ROLLBACK_CLOSED_BEFORE_COMMIT") in detail
# Production must say which candle family and value category triggered
# the rollback, without publishing the stored or incoming market row.
assert ("atomic_refusal", "ATOMIC_CANONICAL_CONFLICT_15M_PRICE") in detail, (
    "C11_HELD_CANONICAL_REFUSAL_NO_CANDLE_CLASS",
    "expected bounded width and value category; no raw OHLCV")

notes.clear()
route._current = lambda _scope: False
assert route.frame(proof) == ()
assert {n[3] for n in notes} == {"ATOMIC_AUTHORITY_BEFORE_ROWS"}
assert not store.range(SYMBOL, MINUTE, E-MINUTE, E, E)

# Successful exact-store input still commits, with unchanged durable rows.
notes.clear()
route._current = lambda _scope: True
clean = (batches[0], batches[1], (QUARTER, (bar(QUARTER, 2.),)))
route.prepared = (proof, scope, object(), clean, False)
assert route.frame(proof) == clean[-1][1]
assert any(n[2:4]==("atomic_phase", "ATOMIC_COMMIT_RETURNED") for n in notes)
assert not any(n[2]=="atomic_refusal" for n in notes)
assert store.range(SYMBOL, MINUTE, E-MINUTE, E, E) == clean[0][1]
print("C11_WARM_CONFLICT_REDACTED_AND_ATOMIC_ROLLBACK")

# 09:00 Mac shape: already-closed preceding 1m rows exist, but the
# just-closed quarter has no rows yet. Re-request overlaps the prefix and
# carries a differing old sample plus a complete valid current tail.
# This may not replace the old record or discard a whole current quarter.
symbol = "OVERLAPUSDT"
scope = SimpleNamespace(generation=2, symbol=symbol, end=E)
stamp = E + 3000

def span(width, start, end, close):
    return tuple(ClosedBar(t, max(t+width, stamp), close, close, close, close, 1., 1.)
                 for t in range(start, end, width))

old_prefix = span(MINUTE, E-30*MINUTE, E-15*MINUTE, 2.)
store.record(symbol, MINUTE, old_prefix)
incoming = span(MINUTE, E-30*MINUTE, E, 1.)
terminal5 = span(FIVE, E-QUARTER, E, 1.)
terminal15 = span(QUARTER, E-QUARTER, E, 1.)
old5 = span(FIVE,E-30*MINUTE,E-QUARTER,2.)
old15 = span(QUARTER,E-30*MINUTE,E-QUARTER,2.)
store.record(symbol,FIVE,old5)
store.record(symbol,QUARTER,old15)
route.prepared = (proof, scope, object(), ((MINUTE,incoming),(FIVE,old5+terminal5),(QUARTER,old15+terminal15)), False)
assert route.frame(proof) == old15+terminal15, (
    "C11_WARM_HISTORICAL_OVERLAP_BLOCKED_FRESH_QUARTER",
    "expected original prior minutes preserved and complete new quarter committed",
    "actual no original decision frame returned")
assert store.range(symbol, MINUTE,E-30*MINUTE,E-QUARTER,stamp) == old_prefix
assert store.range(symbol, MINUTE,E-QUARTER,E,stamp) == incoming[-15:]
assert store.range(symbol, FIVE,E-QUARTER,E,stamp) == terminal5
assert store.range(symbol, QUARTER,E-QUARTER,E,stamp) == terminal15
print("C11_WARM_HISTORICAL_OVERLAP_PRESERVES_OLD_AND_COMMITS_NEW")


# If a new 5m backfill still depends on the disputed old minute, do not
# hide the conflict or claim a partly-written canonical current frame.
unsafe = "UNBOUNDUSDT"
unsafe_scope=SimpleNamespace(generation=3, symbol=unsafe, end=E)
store.record(unsafe, MINUTE, old_prefix)
new5=span(FIVE,E-30*MINUTE,E-QUARTER,1.)+terminal5
route.prepared=(proof,unsafe_scope,object(),((MINUTE,incoming),(FIVE,new5),(QUARTER,terminal15)),False)
assert route.frame(proof)==(), "C11_WARM_DISPUTED_MINUTE_USED_BY_NEW_FIVE"
assert not store.range(unsafe, MINUTE,E-QUARTER,E,stamp)
assert not store.range(unsafe, FIVE,E-QUARTER,E,stamp)
assert store.range(unsafe, MINUTE,E-30*MINUTE,E-QUARTER,stamp)==old_prefix

# #41 Mac 16:15: existing complete historical 1m inputs agree byte for
# byte at the representation boundary, but local fsum 5m quantities are
# one binary unit away from a new exact decimal projection of those same
# inputs. A previous quarter conflict must not roll back the current one.
from dataclasses import replace
from decimal import Decimal
from math import fsum, ulp

symbol = "FLOATBASISUSDT"
scope = SimpleNamespace(generation=4, symbol=symbol, end=E)
t = E - 2 * QUARTER
old_minutes = tuple(ClosedBar(t+i*MINUTE,t+(i+1)*MINUTE,1.,1.,1.,1.,
                              float(v),float(v))
                    for i,v in enumerate(("0.1","0.1","0.1","0","0")))
stored_sum = fsum(x.volume for x in old_minutes)
decimal_sum = float(sum(Decimal(str(x.volume)) for x in old_minutes))
assert abs(stored_sum-decimal_sum)==ulp(decimal_sum)
direct_five=ClosedBar(t,t+FIVE,1.,1.,1.,1.,stored_sum,stored_sum)
computed_five=replace(direct_five,received_ms=stamp,volume=decimal_sum,quote=decimal_sum)
store.record(symbol,MINUTE,old_minutes)
store.record(symbol,FIVE,(direct_five,))
now_minutes=span(MINUTE,E-QUARTER,E,1.)
incoming=((MINUTE,old_minutes+now_minutes),(FIVE,(computed_five,)+terminal5),(QUARTER,terminal15))
notes.clear()
route.prepared=(proof,scope,object(),incoming,False)
assert route.frame(proof)==terminal15, (
    "C11_HISTORICAL_FIVE_NUMERIC_PATH_ROLLED_BACK_CURRENT_QUARTER",
    "expected same proven minute quantities and a complete committed current quarter",
    "actual native strategy frame absent")
assert store.range(symbol,FIVE,t,t+FIVE,stamp)==(direct_five,)
assert store.range(symbol,MINUTE,E-QUARTER,E,stamp)==now_minutes
assert store.range(symbol,QUARTER,E-QUARTER,E,stamp)==terminal15
assert any(n[2:4]==("atomic_phase", "ATOMIC_HISTORICAL_FIVE_BASIS_RETAINED") for n in notes)
print("C11_WARM_HISTORICAL_FIVE_SAME_EXACT_BASIS_PRESERVES_RAW_AND_COMMITS_NEW")

# The same alternate calculation cannot hide an added quantity, a
# different constituent receipt, or a conflict in the just-closed quarter.
for seq,kind in enumerate(("different-quantity","different-minute","terminal"),5):
    sym="FIVEPROOFNEG"+str(seq)+"USDT"
    fence=SimpleNamespace(generation=seq,symbol=sym,end=E)
    store.record(sym,MINUTE,old_minutes)
    if kind=="terminal":
        store.record(sym,FIVE,(replace(terminal5[0],volume=2.),))
        variant=(now_minutes,terminal5)
    else:
        store.record(sym,FIVE,(direct_five,))
        variant=(old_minutes+now_minutes,(replace(computed_five,quote=decimal_sum+1.) if kind=="different-quantity" else computed_five,)+terminal5)
        if kind=="different-minute":
            variant=((replace(old_minutes[0],quote=9.),)+variant[0][1:],variant[1])
    notes.clear()
    route.prepared=(proof,fence,object(),((MINUTE,variant[0]),(FIVE,variant[1]),(QUARTER,terminal15)),False)
    assert route.frame(proof)==(), ("C11_WARM_FIVE_BASIS_ON_UNPROVEN_INPUT",kind)
    assert not store.range(sym,QUARTER,E-QUARTER,E,stamp)
    assert not any(n[3]=="ATOMIC_HISTORICAL_FIVE_BASIS_RETAINED" for n in notes)
    if kind=="terminal":
        d={n[3] for n in notes}
        assert {'ATOMIC_CANONICAL_CONFLICT_5M_QUANTITY','ATOMIC_CANONICAL_TERMINAL'} <= d
    if kind=="different-quantity":
        d={n[3] for n in notes}
        assert {'ATOMIC_CANONICAL_CONFLICT_5M_QUANTITY','ATOMIC_CANONICAL_PRIOR'} <= d
print("C11_WARM_FIVE_BASIS_NEGATIVES_EXACTLY_REFUSED")

# 14:45 next-close regression: a previous-window paper position must not
# prohibit the data offer for unrelated eligible symbols after protection.
# This does not grant an execution intent or allow early protected work.
from unittest.mock import patch
held_bot = SimpleNamespace(config={'dry_run':True}, _owned_revisit_no_positions=False,
                           _owned_revisit_reconciled=True,
                           _owned_revisit_protection_completed=True)
held_sc = SimpleNamespace(worker=SimpleNamespace(freqtrade=held_bot),
                          adapter=SimpleNamespace(ready=SimpleNamespace(store=store)),
                          commit_and_decide=SimpleNamespace(wants_multilane=lambda _s:False),
                          wall=lambda:E+7000)
# A real Scope is hashable. No quote, size, buy or exit method is allowed in
# this isolated test of original closed-minute planning.
from collections import namedtuple
S=namedtuple('S','generation end symbol')
held_scope=S(3,E,'OTHERUSDT')
offering=WarmReleaseBinding(held_sc)
with patch('warm_release_binding.warm_prefix',return_value=((),())):
    actual=offering.eligible(held_scope,E-QUARTER)
    assert actual is True, (
        'C11_OPEN_PAPER_POSITION_STOPPED_UNRELATED_DATA_OFFER',
        'expected original closed-minute acquisition eligible after protection',
        f'actual offer={actual}')
    held_bot._owned_revisit_protection_completed=False
    assert not offering.eligible(S(3,E,'UNSAFEUSDT'),E-QUARTER)
    held_bot._owned_revisit_protection_completed=True
    held_bot._owned_revisit_reconciled=False
    assert not offering.eligible(S(3,E,'UNKNOWNUSDT'),E-QUARTER)
print('C11_OTHER_CANDIDATES_KEEP_DATA_OFFER_WITH_MANAGED_OPEN_PAPER_POSITION')

# Full wallet keeps the native advice path available, even though the
# original order phase was not called. The ready guard is per candidate.
from unified_owner import UnifiedScheduler
from owner_wrapper import OwnedWrapper
from threading import get_ident
observations=[]
pair1,pair2,pair3=('FIRST/USDT:USDT','SECOND/USDT:USDT','THIRD/USDT:USDT')
roster=tuple(SimpleNamespace(pair=p) for p in (pair1,pair2,pair3))
held_bot._owned_revisit_reconciled=True
held_bot.native_paper_exchange=lambda:True
held_bot.strategy=SimpleNamespace(analyze_pair=lambda pair:observations.append(('advice',pair)))
held_bot.observed_ranked=lambda row:row is not roster[-1]
held_bot.get_free_open_trades=lambda:0
sched=SimpleNamespace(_owner=lambda:None,worker=SimpleNamespace(freqtrade=held_bot),
    plan=SimpleNamespace(entries=lambda:(E,roster)),wall=lambda:E+7000,
    commit_and_decide=SimpleNamespace(remaining=lambda:1000),
    adapter=SimpleNamespace(ready=SimpleNamespace(latency_budget=100)),
    has_visible_warm_minute=lambda p,_e:p!=pair2,
    warm=SimpleNamespace(claimed=set(),readiness_at=lambda *_:None),
    offer_after_protection=lambda bot:observations.append(('offer',bot is held_bot)))
sched.advise_managed_after_protection=lambda bot:UnifiedScheduler.advise_managed_after_protection(sched,bot)
wrapper=SimpleNamespace(bot=held_bot,scheduler=sched,fence=SimpleNamespace(
    release_after_observation=lambda:observations.append(('protection_released',True))),
    owner=get_ident(),yielded=True)
# Reset the previous acquisition case explicitly; it ended after protection.
held_bot._owned_revisit_protection_completed=False
assert sched.advise_managed_after_protection(held_bot)==0, 'C11_ADVICE_RAN_BEFORE_POSITION_PROTECTION'
assert not observations, observations
held_bot._owned_revisit_protection_completed=True
OwnedWrapper.after_protection(wrapper)
assert observations==[('protection_released',True),('offer',True),('advice',pair1)],observations
sched.warm.claimed.add((pair1,E))
assert sched.advise_managed_after_protection(held_bot)==0
assert held_bot.get_free_open_trades()==0
print('C11_FULL_PAPER_ACCOUNT_KEEPS_ORIGINAL_ADVICE_AFTER_PROTECTION_NO_ORDER_PATH')

# A symbol may simultaneously be an open native holding and a currently
# authenticated candidate. Before the owner's closed-minute commit, an
# independent holding fetch must not seal the competing direct 5m/15m
# row in the shared strategy store. The hard stop is external to this
# optional state input; do not suppress its own quotes or current minute.
from causal_exit_basis import NativeHoldingEvidence
from time import monotonic_ns
owner_symbol='HELDCOINUSDT'
owner_pair='HELDCOIN/USDT:USDT'
owner_row=SimpleNamespace(pair=owner_pair,symbol=owner_symbol,expires_ns=monotonic_ns()+60_000_000_000)
native_reads=[]
owner_bot=SimpleNamespace(
    config={'dry_run':True},
    native_paper_exchange=lambda:True,
    feed=SimpleNamespace(candidate=lambda p:owner_row if p==owner_pair else None),
    exchange=SimpleNamespace(markets={owner_pair:{'id':owner_symbol}}),
    observed_ranked=lambda candidate:candidate is owner_row,
    _c11_owned_data_lane=SimpleNamespace(yielded=True),
    policy=SimpleNamespace(bars=store,candles=SimpleNamespace(
        query=lambda _bot,sym,width,*_a,**_kw:native_reads.append((sym,width)))))
reader=NativeHoldingEvidence(None)
with patch('causal_exit_basis.wall_ms',return_value=E+1000):
    reader._refresh_current(owner_bot,owner_symbol,E,E+1000,pair=owner_pair)
assert (owner_symbol,MINUTE) in native_reads
assert not any(w in (FIVE,QUARTER) for _,w in native_reads), (
    'C11_HELD_PROTECTION_PREEMPTED_CANDIDATE_WIDE_CANDLE_OWNER',
    'expected held protection leaves 5m/15m ownership with the current exact candidate',
    f'actual widths={[width for _,width in native_reads]}')

# Without an authenticated matching candidate, the same protection-only
# route still owns its original direct fallback. Do not make it dependent
# on an ineligible or expired roster.
for candidate in (None, SimpleNamespace(pair=owner_pair,symbol=owner_symbol,expires_ns=0)):
    native_reads.clear()
    owner_bot.feed.candidate=lambda _p:candidate
    with patch('causal_exit_basis.wall_ms',return_value=E+1000):
        reader._refresh_current(owner_bot,owner_symbol,E,E+1000,pair=owner_pair)
    assert [w for _,w in native_reads if w in (MINUTE,FIVE,QUARTER)] == [MINUTE,FIVE,QUARTER]
print('C11_HELD_AND_CURRENT_CANDIDATE_SHARE_WIDER_CANDLE_OWNER')

# A deferred original scheduler has a wrapper before it installs an
# actual owner; rank presence alone in that state cannot take away the
# only wider-data fallback that the incumbent has during startup.
native_reads.clear()
owner_bot.feed.candidate=lambda _p:owner_row
owner_bot._c11_owned_data_lane=SimpleNamespace(active=None, covers_native_public=lambda *_:False)
with patch('causal_exit_basis.wall_ms',return_value=E+1000):
    reader._refresh_current(owner_bot,owner_symbol,E,E+1000,pair=owner_pair)
assert [w for _,w in native_reads if w in (MINUTE,FIVE,QUARTER)] == [MINUTE,FIVE,QUARTER], (
    'C11_HELD_WIDE_FALLBACK_DEFERRED_WITHOUT_AN_INSTALLED_OWNER',
    'expected protective data fallback remains reachable before native owner installation',
    f'actual widths={[width for _,width in native_reads]}')
print("C11_HELD_WIDE_FALLBACK_REMAINS_WITHOUT_INSTALLED_OWNER")

# Both complete 1m routes can legitimately disagree on distribution across
# the interior of a confirmed quarter even when their strategy 5m/15m
# messages are identical: retain the durable original minutes, select the
# consistent verified wide result, and do not roll back the whole quarter.
consistent='TWOORIGINUSDT'
cross_scope=SimpleNamespace(generation=20,symbol=consistent,end=E)
fixed=list(span(MINUTE,E-QUARTER,E,1.))
with_profile=list(fixed)
with_profile[0]=replace(fixed[0],volume=.5,quote=.5)
with_profile[1]=replace(fixed[1],volume=1.5,quote=1.5)
wide5=tuple(replace(x,volume=5.,quote=5.) for x in terminal5)
wide15=tuple(replace(x,volume=15.,quote=15.) for x in terminal15)
store.record(consistent,MINUTE,fixed)
store.record(consistent,FIVE,wide5)
store.record(consistent,QUARTER,wide15)
route.prepared=(proof,cross_scope,object(),((MINUTE,tuple(with_profile)),(FIVE,wide5),(QUARTER,wide15)),False)
assert route.frame(proof)==wide15, (
    'C11_TERMINAL_EQUIVALENT_WIDE_BLOCKED_BY_CONSTITUENT_DIFFERENCE',
    'expected fully matching wider proof with immutable stored minutes',
    'actual strategy frame absent')
assert store.range(consistent,MINUTE,E-QUARTER,E,stamp)==tuple(fixed)
assert store.range(consistent,FIVE,E-QUARTER,E,stamp)==wide5
assert store.range(consistent,QUARTER,E-QUARTER,E,stamp)==wide15

# The Mac #65 incumbent path can have a valid, incomplete primary minute
# sequence and a directly observed 5m candle. The exact candidate response
# completes the minute sequence; its first projected 5m quantities and last
# 5m/15m prices differ. Keep the original observations,
# fill the absent minute, and make the coherent candidate projection usable.
unequal = 'TWOWIDEUSDT'
unequal_scope = SimpleNamespace(generation=21, symbol=unequal, end=E, expires=E+60_000)
revised = list(fixed)
revised[1] = replace(revised[1], volume=2., quote=2.)
revised[6] = replace(revised[6], volume=0., quote=0.)
revised[14] = replace(revised[14],high=1.012,close=1.006)
selected15=(replace(wide15[0],high=1.012,close=1.006),)
revised5 = (replace(wide5[0],volume=6.,quote=6.),
            replace(wide5[1],volume=4.,quote=4.),replace(wide5[2],high=1.012,close=1.006))
old_incomplete = tuple(x for index,x in enumerate(fixed) if index != 13)
store.record(unequal,MINUTE,old_incomplete)
store.record(unequal,FIVE,wide5)
store.record(unequal,QUARTER,wide15)
notes.clear()
def exact_minute_wire(rows):
    return tuple((r.open_ms,str(r.op),str(r.high),str(r.low),str(r.close),
                  str(r.volume),r.open_ms+MINUTE-1,str(r.quote),0,'0','0','0') for r in rows)

witness=SimpleNamespace(ticket=SimpleNamespace(scope=unequal_scope,lane='1m'),
                        received_ms=stamp,raw=exact_minute_wire(revised),source_proof='a'*64)
route.prepared=(proof,unequal_scope,witness,((MINUTE,tuple(revised)),(FIVE,revised5),(QUARTER,selected15)),False)
actual=route.frame(proof)
assert actual==selected15, (
    'C11_HELD_DISTINCT_PROVEN_FIVE_ROLLED_BACK_COMPLETE_CANDIDATE',
    'expected exact candidate minute projection and committed usable strategy frame',
    f'actual frame_count={len(actual)}; first conflict={[n[3] for n in notes if n[2]=="atomic_refusal"]}')
assert store.range(unequal,MINUTE,E-QUARTER,E,stamp)==tuple(fixed)
assert store.range(unequal,FIVE,E-QUARTER,E,stamp)==wide5
assert store.range(unequal,QUARTER,E-QUARTER,E,stamp)==wide15

assert store.warm_minute_selection(unequal,E,unequal_scope.generation,witness.source_proof,stamp+5000)==(
    (MINUTE,tuple(revised)),(FIVE,revised5),(QUARTER,selected15))
assert any(n[2:4]==('atomic_phase','ATOMIC_WARM_MINUTE_SELECTION_RETAINED') for n in notes)

# Run actual same-owner publication and the original decision-input guard,
# not just the persistence step. RPD must consume the new 5m series rather
# than quietly attributing a checkpoint advanced on the old 5m to this frame.
from c11_primary_decision_seam_v1.rpd5_producer import SegmentStart
from pandas import DataFrame, to_datetime
from committed_projection import FRAME_COLUMNS

anchor=E-QUARTER
origin=E-402*QUARTER
unequal_scope.pair='TWOWIDE/USDT:USDT'
store.set_segment(SegmentStart(unequal,origin,origin))
def warmed_rows(width):
    return tuple(ClosedBar(at,at+width,px,px,px,px,1.,1.) for at in range(origin,anchor,width)
                 for px in (1.0+((at-origin)//QUARTER%19)*.002,))

prior_fives=warmed_rows(FIVE)
prior_quarters=warmed_rows(QUARTER)
store.record(unequal,FIVE,prior_fives)
store.record(unequal,QUARTER,prior_quarters)
for _ in range(3):
    warm_rpd=store.rpd_progress(unequal,anchor,stamp)
assert warm_rpd.next_open==anchor, 'C11_TEST_PREVIOUS_RPD_UNAVAILABLE'
from runtime_facts import NativeEvidence
scope_market={'id':unequal,'info':{'onboardDate':origin}}
unequal_bot=SimpleNamespace(exchange=SimpleNamespace(markets={unequal_scope.pair:scope_market}),
                            native_paper_exchange=lambda:True)
facts=NativeEvidence(SimpleNamespace(bars=store,candles=None),None)
unequal_bot.policy=SimpleNamespace(facts=facts)
segment=store.segment(unequal)
for width in (FIVE,QUARTER):
    for _ in range(3):
        cursor=facts.features.checkpoint.extend(unequal,width,segment,anchor,stamp)
    assert cursor==anchor
sc.worker=SimpleNamespace(freqtrade=unequal_bot)
sc.plan=SimpleNamespace(accepted_candidate=lambda scope:unequal_scope)
full_quarters=prior_quarters[-259:]+selected15
route.prepared=(proof,unequal_scope,witness,
               ((MINUTE,tuple(revised)),(FIVE,prior_fives[-3:]+revised5),(QUARTER,full_quarters)),True)
exact_frame=DataFrame(
    [(to_datetime(r.open_ms,unit='ms',utc=True),*r.payload()[:5]) for r in full_quarters],
    columns=FRAME_COLUMNS)
seen=[]
def native_check():
    gate=unequal_bot._c11_native_primary_handoff
    material,closed=gate.resolve(unequal_scope.pair,unequal_scope,E)
    with patch('runtime_facts.wall_ms',return_value=E+7000):
        clock=facts.entry_clock(unequal_bot,unequal_scope.pair,E)
    assert clock.signal_close==1.006 and clock.atr_entry_source_known, (
        'C11_WARM_ENTRY_FACTS_MIXED_RAW_AND_SELECTED_SOURCES',clock)
    seen.append((material,closed))
    return 'DECIDED'

wrong_frame=exact_frame.copy()
wrong_frame.loc[len(wrong_frame)-1,'volume']=16.
assert route.publish(unequal_scope,lambda:wrong_frame,native_check)==(
    'HOLD_ANALYZER_NOT_DURABLE_NATIVE_FRAME',None)
assert not seen
# The incumbent may already have advanced current derived state from old
# observations before a complete candidate receipt is ready. Finish that
# older advance deliberately instead of waiting for an actual race.
old_current=store.rpd_progress(unequal,E,stamp)
assert old_current.next_open==E and old_current.bars[-1][2]==1.
for width in (FIVE,QUARTER):
    assert facts.features.checkpoint.extend(unequal,width,segment,E,stamp)==E
assert store.range(unequal,QUARTER,anchor,E,stamp)==wide15
before=[]
if store.rpd_progress(unequal,E,sc.wall(),selected_fives=revised5) is None:
    before.append('RPD')
picked=store.warm_minute_selection(unequal,E,unequal_scope.generation,witness.source_proof,sc.wall())
if facts.features.selected_entry(unequal_bot,unequal_scope.pair,E,picked,sc.wall()) is None:
    before.append('ATR')
assert not before, ('C11_ALREADY_ADVANCED_DIFFERS_FROM_VERIFIED_MINUTES',
                    'expected refresh from last unchanged pre-quarter state and preserve raw observations',
                    f'actual indicators absent: {before}')
status,value=route.publish(unequal_scope,lambda:exact_frame,native_check)
assert (status,value)==('ORIGINAL_NATIVE_CALLBACK','DECIDED'),(
    'C11_WARM_SELECTED_BASIS_NEVER_REACHED_NATIVE_CALLBACK',status)
assert len(seen)==1 and seen[0][0][1]==tuple(revised[-10:])
assert store.rpd_progress(unequal,E,sc.wall()).bars[-3:]==[
    [r.high,r.low,r.close,r.volume] for r in revised5]
assert route.publish(unequal_scope,lambda:exact_frame,native_check)==('HOLD_ALREADY_DRAINED',None)
assert len(seen)==1
assert store.range(unequal,FIVE,anchor,E,stamp)==wide5
print('C11_WARM_SELECTED_BASIS_NATIVE_CALLBACK_AND_RPD_SAME_SOURCE')

# Reopen the database itself (not merely the Python reader) after the exact
# candidate selection. The next ordinary close must continue its derived
# lineage, not reintroduce the original numeric observations.
from tempfile import TemporaryDirectory
from atr_er_checkpoint import AtrErCheckpoint

E2=E+QUARTER
stamp2=E2+3_000
next_five=tuple(ClosedBar(at,at+FIVE,1.02,1.03,1.01,1.025,4.,4.)
                for at in range(E,E2,FIVE))
next_quarter=(ClosedBar(E,E2,1.02,1.03,1.01,1.025,12.,12.),)
with TemporaryDirectory() as td:
    fname=td+'/reopen.sqlite'
    sink=CausalBars(fname)
    store.db.backup(sink.db)
    sink.db.close()
    resumed=CausalBars(fname)
    reference=CausalBars(':memory:')
    reference.set_segment(segment)
    reference.record(unequal,FIVE,prior_fives+revised5)
    reference.record(unequal,QUARTER,prior_quarters+selected15)
    for target in (resumed,reference):
        target.record(unequal,FIVE,next_five)
        target.record(unequal,QUARTER,next_quarter)
    for _ in range(3):
        uninterrupted=reference.rpd_progress(unequal,E2,stamp2)
    after=resumed.rpd_progress(unequal,E2,stamp2)
    assert uninterrupted.next_open==after.next_open==E2 and uninterrupted.pack()==after.pack(), (
        'C11_RESTART_DROPPED_SELECTED_RPD_LINEAGE',uninterrupted.next_open,after.next_open)
    source_atr=AtrErCheckpoint(reference)
    resumed_atr=AtrErCheckpoint(resumed)
    for width in (FIVE,QUARTER):
        for _ in range(3):
            source_atr.extend(unequal,width,segment,E2,stamp2)
        resumed_atr.extend(unequal,width,segment,E2,stamp2)
        expected=source_atr.sample(unequal,width,segment,E2,stamp2)
        got=resumed_atr.sample(unequal,width,segment,E2,stamp2)
        assert got is not None and expected==got, (
            'C11_RESTART_DROPPED_SELECTED_ATR_LINEAGE',width,
            'expected uninterrupted selected input', 'actual next-close sample differs')
    assert resumed.range(unequal,QUARTER,anchor,E,stamp2)==wide15
    assert resumed.strategy_fives(unequal,anchor,E,stamp)==wide5
    assert resumed.strategy_quarters(unequal,anchor,E,stamp)==wide15
    assert resumed.strategy_quarters(unequal,anchor,E,stamp2,terminal_end=E)==wide15
    from warm_store_prefix import warm_prefix
    prefix5,prefix15=warm_prefix(resumed,unequal,anchor,E2,stamp2)
    assert (prefix5,prefix15[-1:])==(revised5,selected15), (
        'C11_NEXT_OWNER_FRAME_REUSED_DISPLACED_RAW_HISTORY',
        'expected already-selected 5m and 15m in the next analyzer prefix',
        f'actual closes {tuple(x.close for x in prefix5)} and {prefix15[-1].close}')
    reborn=SimpleNamespace(generation=22,symbol=unequal,pair=unequal_scope.pair,
                          end=E2,expires=E2+60_000)
    native_bot=SimpleNamespace()
    next_sc=SimpleNamespace(worker=SimpleNamespace(freqtrade=native_bot),
        adapter=SimpleNamespace(ready=SimpleNamespace(store=resumed)),wall=lambda:stamp2,
        plan=SimpleNamespace(accepted_candidate=lambda _:reborn))
    revisited=WarmReleaseBinding(next_sc)
    revisited._current=lambda scope: scope is reborn
    fresh_minute=tuple(ClosedBar(at,at+MINUTE,1.02,1.03,1.01,1.025,.8,.8)
                       for at in range(E,E2,MINUTE))
    fresh_wire=SimpleNamespace(ticket=SimpleNamespace(scope=reborn,lane='1m'),
        received_ms=stamp2,source_proof='c'*64,raw=exact_minute_wire(fresh_minute))
    revisited.prepared=(proof,reborn,fresh_wire,
        ((MINUTE,tuple(revised)+fresh_minute),(FIVE,prefix5+next_five),(QUARTER,prefix15+next_quarter)),False)
    current=revisited.frame(proof)
    assert current==prefix15+next_quarter, 'C11_NEXT_OWNER_VALID_PREFIX_COULD_NOT_COMMIT'
    frame=DataFrame([(to_datetime(r.open_ms,unit='ms',utc=True),*r.payload()[:5]) for r in current],
                    columns=FRAME_COLUMNS)
    next_callbacks=[]
    def observe_next():
        material,_=native_bot._c11_native_primary_handoff.resolve(reborn.pair,reborn,E2)
        assert material[0][-2].close==selected15[0].close
        next_callbacks.append(E2)
        return 'NEXT_DECISION'
    assert revisited.publish(reborn,lambda:frame,observe_next)==('ORIGINAL_NATIVE_CALLBACK','NEXT_DECISION')
    assert revisited.publish(reborn,lambda:frame,observe_next)==('HOLD_ALREADY_DRAINED',None)
    assert next_callbacks==[E2]
    resumed.db.close()
    reference.db.close()
print('C11_SELECTED_INDICATORS_CONTINUE_NEXT_CLOSE_AFTER_REOPEN')

# Field shape from #68 first close: at 20:45 candidate selection advanced
# derived 5m samples for 20:35/20:40 before holdings caught up. The exact raw
# 20:35 candle had arrived +1.241 s, but no raw ATR sample existed; selecting
# only the late sample left the still-open trade stalled at 20:34.
from native_protection import FeatureSpan

middle=anchor+FIVE
deadline=middle+MINUTE-1
raw_at_close=tuple(replace(r,received_ms=r.open_ms+FIVE+1241) for r in wide5)
raw_quarter=tuple(replace(r,received_ms=r.open_ms+QUARTER+3205) for r in wide15)
feature_results=[]
for mode in ('original','selected','selected-late-raw'):
    selected=mode!='original'
    scratch=CausalBars(':memory:')
    scratch.set_segment(segment)
    raw=(replace(raw_at_close[0],received_ms=deadline+1),*raw_at_close[1:]) if mode=='selected-late-raw' else raw_at_close
    scratch.record(unequal,FIVE,prior_fives+raw)
    scratch.record(unequal,QUARTER,prior_quarters+raw_quarter)
    f=FeatureSpan(scratch,None)
    for w in (FIVE,QUARTER):
        for _ in range(3):
            got=f.checkpoint.extend(unequal,w,segment,anchor,sc.wall())
        assert got==anchor
    if selected:
        assert f.checkpoint.sample(unequal,FIVE,segment,middle,sc.wall()) is None
        assert f.checkpoint.apply_selected_quarter(
            unequal,segment,E,sc.wall(),((FIVE,revised5),(QUARTER,selected15)))
        assert f.checkpoint.sample(unequal,FIVE,segment,middle,sc.wall())['actual_received_ms']>deadline
    else:
        assert f.checkpoint.extend(unequal,FIVE,segment,middle,deadline)==middle
    policy_bot=SimpleNamespace(exchange=SimpleNamespace(markets={unequal_scope.pair:scope_market}))
    changes=scratch.db.total_changes
    observed=f.read_original_clock(policy_bot,unequal_scope.pair,middle,deadline)
    assert scratch.db.total_changes==changes, 'C11_HISTORICAL_ATR_READ_MUTATED_ACTIVE_CHECKPOINT'
    usable=observed if observed is not None and observed['observed_at_ms']<=deadline else None
    feature_results.append(usable)
    if mode=='selected':
        assert scratch.range(unequal,FIVE,anchor,middle,deadline)==raw_at_close[:1]
        # The native holding consumer must use the as-of view rather than
        # read the latest selection and silently lose historical evidence.
        from causal_exit_basis import Holding, NativeHoldingEvidence
        reader=NativeHoldingEvidence(lambda *_a,**_kw:'NOT_SCHEDULED')
        policy_bot.policy=SimpleNamespace(bars=scratch,facts=SimpleNamespace(features=f))
        hold=Holding.start(middle-MINUTE,1.,.90)
        recent=ClosedBar(middle-MINUTE,middle+1000,1.,1.,1.,1.,1.,1.)
        with patch('causal_exit_basis.advance_close',return_value=hold) as consume:
            assert reader._step(policy_bot,SimpleNamespace(pair=unequal_scope.pair),unequal,hold,
                                recent,.001,.75,False,sc.wall()) is hold
        assert consume.call_args.kwargs['feature']==usable, 'C11_NATIVE_HELD_DID_NOT_USE_ORIGINAL_CLOCK_ATR'
    scratch.db.close()
baseline,repaired,too_late=feature_results
assert too_late is None, 'C11_RECEIPT_KNOWN_ONLY_AFTER_HOLDING_DEADLINE_WAS_FORGED'
assert baseline is not None and repaired==baseline, (
    'C11_HELD_ASOF_ATR_LOST_AFTER_LATE_CANDIDATE_SELECTION',
    'expected original timely 5m receipt to reconstruct the identical as-of ATR/ER',
    f'actual baseline={baseline is not None}, recovered={repaired is not None}')
print('C11_HELD_ATR_ORIGINAL_CLOCK_SURVIVES_LATE_SELECTED_CANDIDATE')

# A declared wide row with no exact use of its receipt is still invalid.
for kind in ('unproved-wide','expired','no-minute'):
    bad='UNPROVEDUSDT'
    bad_scope=SimpleNamespace(generation=21,symbol=bad,end=E,expires=E+60_000)
    store.record(bad,MINUTE,old_incomplete)
    store.record(bad,FIVE,wide5)
    store.record(bad,QUARTER,wide15)
    bad_receipt=SimpleNamespace(ticket=SimpleNamespace(scope=bad_scope,lane='1m'),
        received_ms=stamp,source_proof='b'*64,raw=witness.raw)
    if kind=='expired':
        bad_scope.expires=stamp
    if kind=='no-minute':
        bad_receipt.raw=bad_receipt.raw[:-1]
    bad_five=(replace(revised5[0],volume=7.),*revised5[1:]) if kind=='unproved-wide' else revised5
    route.prepared=(proof,bad_scope,bad_receipt,((MINUTE,tuple(revised)),(FIVE,bad_five),(QUARTER,selected15)),False)
    assert route.frame(proof)==(), ('C11_WARM_SELECTION_UNVERIFIED_RECEIPT_ACCEPTED',kind)
    assert not store.range(bad,MINUTE,E-QUARTER,E,stamp)
    assert not store.db.execute('SELECT 1 FROM warm_minute_selection WHERE symbol=?',(bad,)).fetchone()

# The previous exact holding might be stuck on a missing closed context
# minute. A later validated public backfill can describe that historical
# decision, but must not create the old next-open exit now.
from causal_exit_basis import Holding, NativeHoldingEvidence
from dataclasses import replace
from causal_bars import HOUR

finished=E
opened=finished-30*MINUTE
late_now=finished+3*MINUTE
history_symbol='LATEHELDUSDT'
history_pair='LATEHELD/USDT:USDT'
old=Holding.start(opened,100.,94.)
held=replace(old,old=replace(old.old,last_E=finished-MINUTE),
             atr=replace(old.atr,last_E=finished-MINUTE))
late_context=ClosedBar(opened,late_now,100.,100.,100.,100.,1.,100.)
settlement=ClosedBar(finished-MINUTE,finished+1_000,98.,98.,98.,98.,1.,98.)
ctx=CausalBars(':memory:')
ctx.record(history_symbol,MINUTE,
           (late_context,*span(MINUTE,opened+MINUTE,finished-MINUTE,100.),settlement))
ctx.record(history_symbol,FIVE,
           tuple(ClosedBar(at,at+FIVE+1000,100.,100.,98.,100.,1.,100.)
                 for at in range(opened,finished,FIVE)))
hours_end=finished//HOUR*HOUR
ctx.record(history_symbol,HOUR,
           tuple(ClosedBar(at,at+HOUR,100.,100.,98.,100.,1.,100.)
                 for at in range(hours_end-2*HOUR,hours_end,HOUR)))
facts=dict(known=True,observed_at_ms=finished+1_000,loss_atr15=.10,guard_atr5=.10,
           guard_multiplier=2.,signed_er=.20,previous_signed_er=.20,
           source_at15=finished,source_at5=finished,source_at_er=finished)
probe=SimpleNamespace(policy=SimpleNamespace(bars=ctx,
    facts=SimpleNamespace(features=SimpleNamespace(read=lambda *_a,**_kw:facts))))
trade=SimpleNamespace(pair=history_pair,open_rate=100.)
reader=NativeHoldingEvidence(lambda *_a,**_kw:'NOT_SCHEDULED')
assert not ctx.range(history_symbol,MINUTE,opened,finished,finished+MINUTE-1)
assert len(ctx.range(history_symbol,MINUTE,opened,finished,late_now))==30
assert reader._step(probe,trade,history_symbol,held,settlement,.001,80.,False,finished+10_000) is None
revision=reader._step(probe,trade,history_symbol,held,settlement,.001,80.,False,late_now)
assert revision is not None and revision.old.last_E==finished and revision.old.held, (
    'C11_HELD_MISSING_HISTORICAL_CONTEXT_STALLS_CONTINUATION',
    'expected verified late readback to advance bookkeeping without simulating a past order')
assert not revision.queue() and revision.old.hard_stop==held.old.hard_stop and revision.blocked is None, (
    'C11_HELD_LATE_CONTEXT_QUEUED_EXPIRED_EXIT',revision.queue())

# A timely copy of the same context still produces the original early2
# order decision. Nothing here erases a valid pending action.
timely=CausalBars(':memory:')
timely.record(history_symbol,MINUTE,
              (replace(late_context,received_ms=opened+MINUTE),
               *ctx.range(history_symbol,MINUTE,opened+MINUTE,finished,late_now)))
for width,lo,hi in ((FIVE,opened,finished),(HOUR,hours_end-2*HOUR,hours_end)):
    timely.record(history_symbol,width,ctx.range(history_symbol,width,lo,hi,late_now))
probe.policy.bars=timely
on_time=reader._step(probe,trade,history_symbol,held,settlement,.001,80.,False,finished+10_000)
assert on_time is not None and on_time.early2_pending and on_time.queue()=='EARLY2_QUOTE_BREAK_NEXT_OPEN'
print('C11_LATE_CONTEXT_ADVANCES_WITHOUT_REPLAYING_EXPIRED_EARLY2')

# Actual incumbent read path must request exactly the missing historical
# candle, not fetch an entire listing or write a simulated trade.
from hashlib import sha256
import json
from unittest.mock import patch
from c11_native_rules import archived_buffered_liquidation
fresh=CausalBars(':memory:')
fresh.record(history_symbol,MINUTE,ctx.range(history_symbol,MINUTE,opened+MINUTE,finished,late_now))
fresh.record(history_symbol,MINUTE,
             tuple(ClosedBar(t,t+MINUTE+1000,98.,98.,98.,98.,1.,98.)
                   for t in range(finished,late_now,MINUTE)))
for width,lo,hi in ((FIVE,opened,finished),(HOUR,hours_end-2*HOUR,hours_end)):
    fresh.record(history_symbol,width,ctx.range(history_symbol,width,lo,hi,late_now))
meta={'tick':.001}
tiers=({'minNotional':0,'maintAmt':0.,'maintenanceMarginRate':.005},)
buffer=archived_buffered_liquidation(SimpleNamespace(price=100.,meta=meta,tiers=tiers),10.,200.)
owned_order=SimpleNamespace(order_id='synthetic_dry_run_buy',ft_order_side='buy')
owned_trade=SimpleNamespace(id=1,pair=history_pair,open_rate=100.,initial_stop_loss=94.,orders=[owned_order])
key=sha256(json.dumps([1,history_pair,owned_order.order_id,opened,10.,100.,94.,buffer,.001,None],allow_nan=False).encode()).hexdigest()
with fresh.db:
    fresh.db.execute('CREATE TABLE c11_holding(trade_id INTEGER PRIMARY KEY,binding TEXT NOT NULL,payload TEXT NOT NULL)')
    fresh.db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(1,key,held.pack()))
requests_made=[]
clock_now=late_now+2_000
def fetch_exact(_bot,sym,width,start,end,limit,**kw):
    requests_made.append((sym,width,start,end,limit,kw))
    assert (sym,width,start,end,limit)==(history_symbol,MINUTE,opened,opened+MINUTE,1)
    fresh.record(sym,width,(replace(late_context,received_ms=clock_now),))
probe.policy.bars=fresh
probe.policy.candles=SimpleNamespace(query=fetch_exact)
probe.policy.facts.campaign_entry=lambda _: (opened,10.)
probe.policy.facts.risk_replay_start=lambda *_:opened
probe.policy.facts.market_meta=lambda *_:(meta,tiers)
probe.exchange=SimpleNamespace(markets={history_pair:{'id':history_symbol}})
probe.entry_journal=SimpleNamespace(confirmed_holding=lambda *_:True,supplement_episode=lambda _:None)
probe.config={'dry_run':True}
probe.native_paper_exchange=lambda:True
with patch('causal_exit_basis.wall_ms',return_value=clock_now):
    result=reader.read(probe,owned_trade,late_now)
assert requests_made==[(history_symbol,MINUTE,opened,opened+MINUTE,1,{'contiguous':True})], (
    'C11_INCUMBENT_MISSING_CONTEXT_NOT_AUTOMATICALLY_REQUESTED',requests_made)
assert result is not None and result.state.old.held and not result.state.queue()
assert fresh.range(history_symbol,MINUTE,opened,opened+MINUTE,clock_now)[0].received_ms==clock_now

# More than seven persisted batches, with a fresh reader opened halfway;
# do not confuse the first recovered minute with usable current risk.
# The market/feature tape below predefines uneventful later minutes,
# unlike the actual holding whose full long replay is separately required.
long_end=finished+225*MINUTE
clock_now=long_end+2_000
complete=CausalBars(':memory:')
complete.record(history_symbol,MINUTE,ctx.range(history_symbol,MINUTE,opened+MINUTE,finished,clock_now))
complete.record(history_symbol,MINUTE,
    tuple(ClosedBar(t,t+MINUTE+1000,98.,98.,98.,98.,1.,98.)
          for t in range(finished,long_end,MINUTE)))
for width in (FIVE,QUARTER,HOUR):
    beginning=(opened//width-2)*width
    complete.record(history_symbol,width,
        tuple(ClosedBar(t,t+width+1000,100.,100.,98.,98.,1.,100.)
              for t in range(beginning,long_end//width*width,width)))
with complete.db:
    complete.db.execute('CREATE TABLE c11_holding(trade_id INTEGER PRIMARY KEY,binding TEXT NOT NULL,payload TEXT NOT NULL)')
    complete.db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(1,key,held.pack()))
probe.policy.bars=complete
def fetch_once(_bot,sym,width,start,end,limit,**kw):
    assert (sym,width,start,end,limit)==(history_symbol,MINUTE,opened,opened+MINUTE,1)
    requests_made.append((sym,width,start,end,limit,kw))
    complete.record(sym,width,(replace(late_context,received_ms=clock_now),))
probe.policy.candles.query=fetch_once
probe.policy.facts.features.read=lambda _bot,_pair,end,**_kw:dict(facts,
    observed_at_ms=end,source_at15=end//QUARTER*QUARTER,
    source_at5=end//FIVE*FIVE,source_at_er=end//QUARTER*QUARTER)
requests_made.clear()
frontier=held.old.last_E
with patch('causal_exit_basis.wall_ms',return_value=clock_now):
    for i in range(8):
        if i==3:
            reader=NativeHoldingEvidence(lambda *_a,**_kw:'NOT_SCHEDULED')
        basis=reader.read(probe,owned_trade,long_end)
        saved=Holding.restore(complete.db.execute(
            'SELECT payload FROM c11_holding WHERE trade_id=1').fetchone()[0])
        assert frontier<saved.old.last_E<=min(frontier+30*MINUTE,long_end), (
            'C11_LONG_HELD_REPLAY_FRONTIER',i,frontier,saved.old.last_E,saved.blocked)
        assert saved.old.held and saved.old.hard_stop==94. and not saved.queue()
        frontier=saved.old.last_E
        assert (basis is not None)==(frontier==long_end)
assert frontier==long_end and len(requests_made)==1
print('C11_LONG_HELD_REPLAY_PERSISTS_FRONTIER_READER_REPLACED_ONCE')

# BANANA-shaped causality: actual isolated market receipt carried exactly the
# post-fill context minute on a different clock than the starting risk phase.
# 29 newer bars and policy facts are already validated; no private data.
live_errors=[]
for phase in ('prewarm_before_decision','refill_during_decision','candidate_owner_already_pending',
              'native_reply_after_deadline'):
    clock_now=finished+(10_000 if phase=='refill_during_decision' else -MINUTE+2_000)
    prepared=CausalBars(':memory:')
    prepared.record(history_symbol,MINUTE,ctx.range(history_symbol,MINUTE,opened+MINUTE,finished,late_now))
    for width,lo,hi in ((FIVE,opened,finished),(HOUR,hours_end-2*HOUR,hours_end)):
        prepared.record(history_symbol,width,ctx.range(history_symbol,width,lo,hi,late_now))
    prepared.record(history_symbol,QUARTER,
        tuple(ClosedBar(t,t+QUARTER+1000,100.,100.,98.,98.,1.,100.)
              for t in range(opened,finished,QUARTER)))
    first_full_after_fill=opened+MINUTE
    original_binding=sha256(f'{key}:post-fill:{first_full_after_fill}'.encode()).hexdigest()
    with prepared.db:
        prepared.db.execute('CREATE TABLE c11_holding(trade_id INTEGER PRIMARY KEY,binding TEXT NOT NULL,payload TEXT NOT NULL)')
        prepared.db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(1,original_binding,held.pack()))
    calls=[]
    def acquire_lead(_bot,sym,width,start,end,limit,**kw):
        global clock_now
        calls.append((sym,width,start,end,limit,kw))
        assert (sym,width,start,end,limit)==(history_symbol,MINUTE,opened,opened+MINUTE,1)
        if phase=='native_reply_after_deadline':
            clock_now=finished+MINUTE+1_000
        prepared.record(sym,width,(replace(late_context,received_ms=clock_now),))
    probe.policy.bars=prepared
    probe.policy.candles=SimpleNamespace(query=acquire_lead)
    probe.policy.facts.risk_replay_start=lambda *_:first_full_after_fill
    probe.policy.facts._paper_fill_uses_executable_quote=lambda *_:True
    reader=NativeHoldingEvidence(lambda *_a,**_kw:'NOT_SCHEDULED')
    with patch('causal_exit_basis.wall_ms',side_effect=lambda:clock_now):
        if phase=='prewarm_before_decision':
            lookahead=reader.read(probe,owned_trade,finished-MINUTE)
            assert lookahead is not None and not lookahead.state.queue()
            if len(calls)!=1:
                live_errors.append((phase,'expected held scope to request missing leading minute before deadline',calls))
        clock_now=finished+10_000
        if phase=='candidate_owner_already_pending':
            probe._c11_owned_data_lane=SimpleNamespace(covers_native_public=lambda sym,width,start,end,count:
                (sym,width,start,end,count)==(history_symbol,MINUTE,opened,finished,30))
            assert reader.read(probe,owned_trade,finished) is None and not calls
            clock_now+=1_000
            prepared.record(history_symbol,MINUTE,(replace(late_context,received_ms=clock_now),))
        latest=reader.read(probe,owned_trade,finished)
        # Subsequent passes may inspect the same durable decision; they must
        # not rerequest the exact input, replay old actions, or create orders.
        again=reader.read(probe,owned_trade,finished)
    if phase=='candidate_owner_already_pending':
        del probe._c11_owned_data_lane
    expected=[] if phase=='candidate_owner_already_pending' else [
        (history_symbol,MINUTE,opened,opened+MINUTE,1,{'contiguous':True})]
    found=latest.state.queue() if latest is not None else None
    wanted=None if phase=='native_reply_after_deadline' else 'EARLY2_QUOTE_BREAK_NEXT_OPEN'
    if calls!=expected or found!=wanted:
        live_errors.append((phase,'expected exact measured receipt and original valid E2 decision',
                            'requests',calls,'decision',found))
    if phase=='native_reply_after_deadline':
        past=Holding.restore(prepared.db.execute(
            'SELECT payload FROM c11_holding WHERE trade_id=1').fetchone()[0])
        assert latest is None and again is None and past.old.last_E==finished and not past.queue()
    if latest is not None:
        assert again is not None and again.state.pack()==latest.state.pack()
        assert latest.state.old.hard_stop==94. and latest.state.old.held
assert not live_errors, ('C11_HELD_EARLY2_LEADING_CONTEXT_NOT_REQUESTED_WHILE_ACTIONABLE',live_errors)
print('C11_HELD_EARLY2_CONTEXT_REFILLED_BEFORE_OR_WITHIN_DECISION_NO_DUPLICATE')
