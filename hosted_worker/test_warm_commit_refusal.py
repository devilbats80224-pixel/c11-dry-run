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
