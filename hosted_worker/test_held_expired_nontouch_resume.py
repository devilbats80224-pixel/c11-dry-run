"""A late paper price may only repair a proved no-action state, never a sale."""
from dataclasses import replace
from types import SimpleNamespace as N

from causal_bars import CausalBars, ClosedBar, MINUTE as M, QUARTER as Q
from causal_exit_basis import Holding, NativeHoldingEvidence
try:
    from paper_holding_continuity import PaperHoldingContinuity
except ModuleNotFoundError as e:
    if e.name!='paper_holding_continuity':
        raise
    PaperHoldingContinuity=NativeHoldingEvidence

E=900*Q+4*M
symbol='HOLDINGUSDT'
pair='HOLDING/USDT:USDT'
entry=E-91*M
base=Holding.start(entry,100.,94.)
base=replace(base,old=replace(base.old,last_E=E-M),atr=replace(base.atr,last_E=E-M))
now=E+3*M
deadline=E+M-1

def case(which, *, late=True):
    state=base
    e=E if which!='quarter' else E-4*M
    if which=='quarter':
        state=replace(state,old=replace(state.old,last_E=e-M),atr=replace(state.atr,last_E=e-M))
    if which=='scheduled_weak':
        state=replace(state,old=replace(state.old,entry_E=e-90*M))
    if which=='queued':
        state=replace(state,early2_pending=True)
    receipt=e+(M+5 if late else 5)
    low=94. if which=='touch' else 100.
    row=ClosedBar(e-M,receipt,101.,102.,low,101.5,1.,101.5)
    timed=[]
    def feature(_bot,p,e0,at):
        assert (p,e0,at)==(pair,e,e+M-1)
        timed.append(at)
        visible=at+1 if which=='late_feature' else at
        return dict(loss_atr15=1.,guard_atr5=1.,guard_multiplier=2.,
                    signed_er=.2,previous_signed_er=.2,source_at15=e//Q*Q,
                    source_at5=e//(5*M)*(5*M),source_at_er=e//Q*Q,
                    observed_at_ms=visible)
    def no_order(*_):
        raise AssertionError('C11_EXPIRED_HOLDING_MUST_NOT_DISPATCH')
    bot=N(config={'dry_run':which!='live'},native_paper_exchange=lambda:True,
          execute_trade_exit=no_order)
    trade=N(pair=pair,open_rate=100.,has_open_orders=which=='pending')
    with CausalBars(':memory:').db as db:
        store=N(db=db,range=lambda *_:())
        bot.policy=N(bars=store,facts=N(features=N(read_original_clock=feature)))
        native=(PaperHoldingContinuity if late else NativeHoldingEvidence)(lambda *_a,**_k:'NOT_SCHEDULED')
        # Exercise the real _step as-of gate for late versus on-time public
        # inputs, with the actual native projection and original features.
        result=native._step(bot,trade,symbol,state,row,.01,82.,which=='supplemental',now)
    if which=='clear':
        assert result and result.old.last_E==E and not result.queue() and not result.blocked, (
            'C11_PROVED_EXPIRED_NONTOUCH_DID_NOT_RESUME',result)
        assert timed==[deadline]
        return result
    assert result is None, ('C11_EXPIRED_UNSAFE_HOLDING_RESUMED',which,result)
    if which=='late_feature':
        assert timed==[deadline]
    else:
        assert not timed

original=case('clear',late=False)
restored=case('clear')
assert original.pack()==restored.pack(), 'C11_EXPIRED_NONTOUCH_ALTERED_ORIGINAL_STATE'
for why in ('touch','queued','quarter','late_feature','pending','live','supplemental','scheduled_weak'):
    case(why)
calls=[]
gap=PaperHoldingContinuity(None)
t=N(id=7,has_open_orders=False)
bot=N(config={'dry_run':True},native_paper_exchange=lambda:True,
      entry_journal=N(owns=lambda x:x is t),
      policy=N(bars=N(range=lambda *_:()),candles=N(query=lambda *a,**k:calls.append((a,k)))))
gap._pending_gap[t.id]=(t,symbol,E-M,E)
assert not calls
gap.flush_after_protection(bot)
assert len(calls)==1 and calls[0][0][2:]==(M,E-M,E,1)
gap.flush_after_protection(bot)
assert len(calls)==1
t.has_open_orders=True
gap._pending_gap[t.id]=(t,symbol,E-M,E)
gap.flush_after_protection(bot)
assert len(calls)==1
print('C11_EXPIRED_HOLDING_PROVED_NONTOUCH_WITHOUT_HISTORICAL_ORDER')

# Same shape as the midnight incident: the first old bar is already present
# with a genuinely late receipt, three following bars are absent, and recent
# bars are present. Fetching the current bar or skipping known first is not a
# substitute for discovering the exact missing interior span.
from unittest.mock import patch

quarter = 1001*Q
cursor = quarter-2*M
current = quarter+5*M
clock = current+10
campaign = replace(base,old=replace(base.old,last_E=cursor,entry_E=quarter-81*M),
                   atr=replace(base.atr,last_E=cursor))
fixture = CausalBars(':memory:')
db = fixture.db
db.execute('CREATE TABLE c11_holding (trade_id INTEGER PRIMARY KEY,payload TEXT NOT NULL)')
db.execute('INSERT INTO c11_holding VALUES (?,?)',(7,campaign.pack()))
held_trade=N(id=7,pair=pair,has_open_orders=False)
present={cursor,quarter+2*M,quarter+3*M,quarter+4*M}
requests=[]

def exact_range(_symbol,width,l,r,asof):
    assert _symbol==symbol and width==M and asof==clock
    opens=range(l,r,M)
    return tuple(ClosedBar(t,clock-1,101.,102.,100.,101.5,1.,101.5) for t in opens) if all(t in present for t in opens) else ()

def query(_bot,_symbol,width,l,r,n,*,contiguous):
    assert _symbol==symbol and width==M and contiguous and n==(r-l)//M
    requests.append((l,r,n))
    present.update(range(l,r,M))

holding=PaperHoldingContinuity(None)
held_bot=N(config={'dry_run':True},native_paper_exchange=lambda:True,
           exchange=N(markets={pair:{'id':symbol}}),
           entry_journal=N(owns=lambda t: t is held_trade,supplement_episode=lambda _t:None),
           policy=N(bars=N(db=db,range=exact_range),candles=N(query=query)))
with patch('paper_holding_continuity.wall_ms',return_value=clock), \
     patch.object(NativeHoldingEvidence,'read',return_value=None):
    assert holding.read(held_bot,held_trade,current) is None
    assert not requests
    holding.flush_after_protection(held_bot)
    assert requests==[(quarter-M,quarter+2*M,3)], (
        'C11_HELD_INTERIOR_GAPS_NOT_REQUESTED',requests)
    assert db.execute('SELECT payload FROM c11_holding WHERE trade_id=7').fetchone()==(campaign.pack(),)
    holding.read(held_bot,held_trade,current)
    holding.flush_after_protection(held_bot)
    assert len(requests)==1, 'C11_HELD_ARRIVED_MINUTES_REQUESTED_TWICE'
db.close()
print('C11_HELD_INTERIOR_GAPS_ACQUIRED_WITHOUT_REPLAYING_OLD_DECISIONS')

# Closed quarter arrived late. Rebuild only a no-order prefix with the original
# kernel, then require the ordinary current-minute path again.
resume_e=1200*Q
start=resume_e-M
actual=resume_e+8*M
fresh_state=Holding.start(resume_e-45*M,100.,94.)
fresh_state=replace(fresh_state,old=replace(fresh_state.old,last_E=start),
                    atr=replace(fresh_state.atr,last_E=start))
def quarter_resume(*, feature_ready=True, low=100., mode=True, entered=None, close=101.5, weak=None):
    e=resume_e
    s=fresh_state
    if entered is not None:
        s=replace(s,old=replace(s.old,entry_E=entered))
    feature=dict(loss_atr15=1.,guard_atr5=1.,guard_multiplier=2.,
                 signed_er=.2,previous_signed_er=.2,source_at15=e,source_at5=e,
                 source_at_er=e,observed_at_ms=actual-1)
    def warm(_bot,_pair,at,*,allow_fetch):
        assert at==e and allow_fetch is False
        return ('ATR_ER_KNOWN',feature) if feature_ready else ('ATR_ER_CONTIGUOUS_INPUT_PENDING',None)
    b=N(config={'dry_run':mode},native_paper_exchange=lambda:True,
        policy=N(bars=N(range=lambda *_:()),
                 facts=N(features=N(read_original_clock=lambda *_:None,warm=warm))))
    t=N(id=1,pair=pair,open_rate=100.,has_open_orders=False)
    candle=ClosedBar(start,actual-1,101.,102.,low,close,1.,close)
    return PaperHoldingContinuity(lambda *_a,**_k:weak)._step(b,t,symbol,s,candle,.01,82.,False,actual)

p=quarter_resume()
assert p is not None and p.old.last_E==resume_e and p.atr.last_E==resume_e and not p.queue(), (
    'C11_EXPIRED_QUARTER_CANNOT_RESUME_FROM_VERIFIED_NO_ACTION',p)
assert quarter_resume(feature_ready=False) is None
assert quarter_resume(low=94.) is None
assert quarter_resume(mode=False) is None
# A scheduled weak sample may be reconstructed from price alone if that
# price is above entry; early2 never reconstructs from an empty context.
assert quarter_resume(entered=resume_e-90*M) is not None
assert quarter_resume(entered=resume_e-30*M) is None
assert quarter_resume(entered=resume_e-90*M,low=98.,close=99.) is None
known_unknown=quarter_resume(entered=resume_e-90*M,low=98.,close=99.,weak='UNKNOWN_REQUIRED_QUANTITY')
assert known_unknown is not None and known_unknown.weak_run==0 and not known_unknown.queue()
print('C11_NIGHT_GAP_QUARTER_RETROSPECTIVE_NO_ACTION_ONLY')

# A timely retained minute can fail its first +4% transition because one
# completed hour was absent. Prove native repair without an old execution.
from causal_bars import HOUR
hour_end=E//HOUR*HOUR
periods=(
    ClosedBar(hour_end-2*HOUR,hour_end-HOUR+1,100.,104.,98.,101.,10.,1000.),
    ClosedBar(hour_end-HOUR,now-1,101.,108.,100.,105.,20.,2000.),
)
feature=dict(loss_atr15=1.,guard_atr5=1.,guard_multiplier=2.,
             signed_er=.2,previous_signed_er=.2,source_at15=E//Q*Q,
             source_at5=E//(5*M)*(5*M),source_at_er=E//Q*Q,
             observed_at_ms=E+100)
def held_hour(available, clock, low=101.2, paper=True):
    native=PaperHoldingContinuity(lambda *_a,**_k:'NOT_SCHEDULED')
    def ranges(_,width,a,b,at):
        if width!=HOUR:
            return ()
        rows=tuple(row for row in periods[:available] if a<=row.open_ms<b and row.received_ms<=at)
        return rows if len(rows)==(b-a)//width else ()
    bot=N(config={'dry_run':paper},native_paper_exchange=lambda:True,
          policy=N(bars=N(range=ranges),facts=N(features=N(read_original_clock=lambda *_:feature))))
    trade=N(id=32,pair=pair,open_rate=100.,has_open_orders=False)
    bar=ClosedBar(E-M,E+200,104.,106.,low,104.5,10.,1045.)
    step=native._step(bot,trade,symbol,base,bar,.01,82.,False,clock)
    return step,native._pending_context
out,staged=held_hour(1,E+1000)
assert out is None and set(staged)=={(32,HOUR,hour_end)}, 'C11_TIMELY_HELD_HOUR_GAP_NOT_STAGED'
out,staged=held_hour(1,now)
assert out is None and set(staged)=={(32,HOUR,hour_end)}, 'C11_EXPIRED_HELD_HOUR_GAP_NOT_STAGED'
out,staged=held_hour(2,now)
assert out is not None and out.old.last_E==out.atr.last_E==E and out.old.gate=='PASS'
assert not staged and out.old.hard_stop==94. and not out.queue() and not out.blocked and out.old.held
out,_=held_hour(2,now,low=94.)
assert out is None or out.blocked, 'C11_LATE_HOUR_CANNOT_INVENT_A_HISTORICAL_FILL'
print('C11_RETAINED_HOUR_CONTEXT_RESTORES_PROVED_NO_ACTION_ONLY')
