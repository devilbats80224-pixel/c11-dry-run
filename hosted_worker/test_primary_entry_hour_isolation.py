"""An hour-context read must not erase an authenticated primary signal."""
from types import SimpleNamespace as N
from unittest.mock import patch
import sqlite3

from bridge_protocol import Refused
from entry_verdict_receipt import ACTIVE
from standalone_policy import StandalonePolicy

E = 1795883400000
PAIR = 'FOGO/USDT:USDT'
SYMBOL = 'FOGOUSDT'


def probe(error=None, *, signal=True, elapsed=0):
    now = [E + 8021]
    policy = object.__new__(StandalonePolicy)
    policy.slots = N(ready=True)
    result = {'valid_until_ms': E + 60000}
    calls = []

    def hour(_, symbol, end):
        calls.append((symbol, end))
        now[0] += elapsed
        if error is not None:
            raise error

    policy.candles = N(update_entry_hour=hour)
    policy.bars = N(inputs=lambda *a, **k: result if signal else None)
    state = [None]
    token = ACTIVE.set(state)
    try:
        with patch('time.time_ns', side_effect=lambda: now[0] * 1_000_000), \
                patch('standalone_policy.native_primary_read', return_value=(object(), object())):
            value = policy.primary_inputs(N(), PAIR, N(symbol=SYMBOL))
    finally:
        ACTIVE.reset(token)
    return value is result, state[0], calls


for error in (Refused('C11_PUBLIC_KLINE_RESPONSE'), sqlite3.OperationalError('synthetic transient write failure')):
    passed, reason, calls = probe(error)
    assert passed and reason is None and calls == [(SYMBOL, E)], (
        'C11_PRIMARY_SIGNAL_ERASED_BY_ENTRY_HOUR', type(error).__name__,
        'expected preserved authenticated signal', 'actual', passed, reason, calls)
assert probe() == (True, None, [(SYMBOL, E)])
assert probe(signal=False) == (False, None, [])
assert probe(elapsed=60000) == (False, 'NATIVE_READ_SCOPE_EXPIRED', [(SYMBOL, E)])
# Required signal evidence still cannot produce a decision if the actual
# primary handoff or computation fails.
def required_failure(lane):
    policy = object.__new__(StandalonePolicy)
    policy.slots = N(ready=True)
    failure = ValueError('fixture-content-must-not-leak')
    policy.bars = N(inputs=(lambda *_a, **_k: None))
    token = ACTIVE.set(marks := [None])
    try:
        options = (dict(side_effect=failure) if lane == 'handoff'
                   else dict(return_value=(object(), object())))
        with patch('time.time_ns', return_value=(E + 8021) * 1_000_000), \
                patch('standalone_policy.native_primary_read', **options), \
                patch.object(policy.bars, 'inputs', side_effect=failure), \
                patch('standalone_policy._LOG.warning') as warning:
            assert policy.primary_inputs(N(), PAIR, N(symbol=SYMBOL)) is None
            diagnostic = str(warning.call_args)
            assert 'INPUT_SHAPE_OR_COMPUTATION' in diagnostic
            assert 'fixture-content-must-not-leak' not in diagnostic
    finally:
        ACTIVE.reset(token)
    return marks[0]


assert required_failure('handoff') == 'NATIVE_EVIDENCE_HANDOFF_ERROR'
assert required_failure('features') == 'NATIVE_EVIDENCE_FEATURE_INPUT_ERROR'
print('C11_PACKAGED_PRIMARY_SIGNAL_PRESERVED_DURING_ENTRY_HOUR_FAILURE')


def sized_using_real_closed_hour(*, have_hour, failed_refresh):
    from causal_bars import CausalBars, ClosedBar, FIVE, HOUR, MINUTE, QUARTER
    from c11_native_rules import archived_buffered_liquidation, paper_entry
    from c11_primary_decision_seam_v1.primary_seam import Scope
    from entry_verdict_receipt import ORDER_FACT
    from freqtrade.persistence import Trade
    from runtime_facts import EntryClock

    bars = CausalBars(':memory:')
    at = E+8000
    pair = PAIR
    features = {'scope':Scope(SYMBOL,E), 'valid_until_ms':E+60_000}
    hour = E//HOUR*HOUR
    policy = object.__new__(StandalonePolicy)
    policy.slots = N(ready=True, allow=lambda *_: True)
    policy.bars = bars
    bot = N(exchange=N(),wallets=N(get_total_stake_amount=lambda:1000.,
                                    get_available_stake_amount=lambda:1000.))
    precision = dict(lot=1.,tick=.0001,minqty=1.,maxqty=200_000.,
                     minnotional=5.,maxcost=float('inf'))
    tiers = ({'minNotional':0,'maintAmt':0.,'maintenanceMarginRate':.005,
              'maxNotional':1e9,'maxLeverage':20},)

    def update(*_):
        if failed_refresh:
            raise Refused('C11_PUBLIC_KLINE_RESPONSE')

    policy.candles = N(update_entry_hour=update)
    try:
        for width, count, quote in ((MINUTE,30,3e5),(FIVE,9,1443975.0762),(QUARTER,3,4e6)):
            bars.record(SYMBOL,width,[
                ClosedBar(t,t+width,.9229,.93,.91,.9229,25.,quote)
                for t in range(E-count*width,E,width)])
        if have_hour:
            bars.record(SYMBOL,HOUR,[
                ClosedBar(hour-HOUR,hour,.9229,.93,.91,.9229,100.,46502645.5493)])
        with patch('time.time_ns',return_value=at*1_000_000), \
             patch('standalone_policy.native_primary_read',return_value=(object(),object())), \
             patch.object(bars,'inputs',return_value=features), \
             patch('standalone_policy.market_meta',return_value=(precision,tiers)), \
             patch.object(Trade,'get_open_trades',return_value=[]):
            signal = policy.primary_inputs(bot,pair,N(symbol=SYMBOL))
            assert signal is features, 'C11_REAL_PRIOR_HOUR_REFRESH_MUTATED_POSITIVE'
            token = ORDER_FACT.set(reason := [None])
            try:
                facts=policy.entry_facts(bot,pair,signal,entry_clock=EntryClock(pair,E,.9229,E+55_000,True))
                plan=paper_entry(facts,slots=policy.slots,buffered_liquidation=archived_buffered_liquidation)
                return plan, reason[0]
            finally:
                ORDER_FACT.reset(token)
    finally:
        bars.db.close()


fresh, fresh_reason = sized_using_real_closed_hour(have_hour=True,failed_refresh=False)
cached, cached_reason = sized_using_real_closed_hour(have_hour=True,failed_refresh=True)
assert fresh is not None and fresh.quantity>0 and cached==fresh and fresh_reason is cached_reason is None, (
    f'C11_CACHED_EXACT_HOUR_MUST_KEEP_ORIGINAL_NATIVE_PLAN expected={fresh} actual={cached} {fresh_reason} {cached_reason}')
assert sized_using_real_closed_hour(have_hour=False,failed_refresh=True)==(None,'ENTRY_FACTS_PRIOR_HOUR_UNAVAILABLE'), (
    'C11_MISSING_PRIOR_HOUR_MUST_NOT_FABRICATE_SIZE')
print('C11_PACKAGED_HOUR_ERROR_PRESERVES_ORIGINAL_CACHED_SIZE_AND_REJECTS_UNKNOWN_SIZE')


def probe_sweep_hour(*,already_closed=False,error=None):
    # The original sweep signal is already authenticated. The same last
    # closed hour used by primary/NW5 must be made available for its sizing.
    from native_worker import PaperBot
    from archived_routes import Sweep
    calls=[]
    hour=[already_closed]
    locked=E+1000
    offer=Sweep(SYMBOL,E-900000,E-600000,E,2.0,None)
    candidate=N(symbol=SYMBOL,generation=17,expires_ns=9999999)
    bot=N(_sweep_offer=offer,feed=N(candidate=lambda p:candidate if p==PAIR else None),
          observed_ranked=lambda c:c is candidate)
    expected=N(incumbent=(),pair=PAIR)
    def fetch(owner,symbol,end):
        assert owner is bot
        calls.append((symbol,end))
        if error is not None:raise error
        hour[0]=True
    def facts(owner,p,features):
        assert owner is bot and p==PAIR and features['scope'].end_ms==E
        if hour[0]:
            bot._entry_open_clock=N(signal_close=2.0)
            return expected
        return None
    bot.policy=N(candles=N(update_entry_hour=fetch),entry_facts=facts)
    with patch('time.time_ns',return_value=locked*1000000), patch('time.monotonic_ns',return_value=1):
        out,features=PaperBot.supplement_inputs(bot,PAIR)
    return (out is expected,bool(features),calls)


assert probe_sweep_hour()==(True,True,[(SYMBOL,E)]), (
    'C11_SWEEP_POSITIVE_NEVER_REQUESTED_REQUIRED_CLOSED_HOUR expected=original_sizing actual=unavailable')
assert probe_sweep_hour(already_closed=True,error=Refused('C11_PUBLIC_KLINE_RESPONSE'))==(
    True,True,[(SYMBOL,E)])
assert probe_sweep_hour(error=Refused('C11_PUBLIC_KLINE_RESPONSE'))==(
    False,False,[(SYMBOL,E)])
print('C11_PACKAGED_SWEEP_USES_ORIGINAL_CLOSED_HOUR_FOR_SIZING')
