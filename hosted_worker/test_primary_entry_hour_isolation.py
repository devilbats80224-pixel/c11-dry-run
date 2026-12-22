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
assert sized_using_real_closed_hour(have_hour=False,failed_refresh=True)==(fresh,None), (
    'C11_MISSING_QUOTE_ONLY_HOUR_MUST_NOT_CHANGE_NATIVE_SIZE')
print('C11_PACKAGED_MISSING_QUOTE_ONLY_HOUR_PRESERVES_NATIVE_SIZE')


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


def packaged_nw5_quote_transport_failure(*, scope_current, close_current):
    from native_worker import PaperBot
    from nw5_entry import Nw5Offer

    offer = Nw5Offer(SYMBOL, E-300000, E, 2., True)
    candidate = N(symbol=SYMBOL, generation=17, expires_ns=9999999)
    bot = N(entry_journal=N(pending_nw5=offer),
            feed=N(candidate=lambda _:candidate), observed_ranked=lambda _:scope_current)
    accepted = N()
    def unusable_quote(*_):
        raise Refused('C11_PUBLIC_KLINE_RESPONSE')
    def entry_facts(owner, pair, features):
        assert pair == PAIR and features['scope'].end_ms == E
        owner._entry_open_clock = N(signal_close=2. if close_current else 3.)
        return accepted
    bot.policy = N(candles=N(update_entry_hour=unusable_quote), entry_facts=entry_facts)
    with patch('time.time_ns',return_value=(E+1000)*1000000), \
         patch('time.monotonic_ns',return_value=1), patch('native_worker.log_evidence_error'):
        got,features = PaperBot.nw5_inputs(bot,PAIR)
    return got is accepted and bool(features)


assert packaged_nw5_quote_transport_failure(scope_current=True, close_current=True)
assert not packaged_nw5_quote_transport_failure(scope_current=False, close_current=True)
assert not packaged_nw5_quote_transport_failure(scope_current=True, close_current=False)

# AKE 2026-11-01 03:15 Taiwan, earliest original sweep in the approved
# final partial-fee / early-half / book-cap archive. FIELDS.json SHA256:
# 94ea9feda917008957df44354ba75e0452377ab758ed3732189759d766d071d4.
# Metadata SHA256 97ff6de7870a753aa05b014af6de1e3bd609400708b5a4115c31316ee1118630.
# Venue tiers SHA256 468f6ba9b98717f647c5c442b2325bb194cee8fde03a26bd0ff45598f8a368c5.
# Raw timestamps below are opens, normalized to milliseconds. OHLC and
# quote volumes are from the verified archived slices. 1m quote is absent
# from that schema and is unused in the tested STRUCT40 computation.
AKE_CANDLES = {
    '1m': (  # 37411d9e7e083852fb4d3a25f367a5df653d4c6151ec5274c8f3d5611abdc669
        (1793472300000, 0.011389, 0.011442, 0.011314, 0.011352, 10239990.0, None),
        (1793472360000, 0.011361, 0.011503, 0.01135, 0.011496, 7935577.0, None),
        (1793472420000, 0.011496, 0.011542, 0.011442, 0.011462, 5043415.0, None),
        (1793472480000, 0.011462, 0.011497, 0.011253, 0.011396, 12933285.0, None),
        (1793472540000, 0.011394, 0.011396, 0.011314, 0.01137, 4206411.0, None),
        (1793472600000, 0.01137, 0.011431, 0.011317, 0.011394, 7119679.0, None),
        (1793472660000, 0.011393, 0.011482, 0.011392, 0.011434, 3575327.0, None),
        (1793472720000, 0.011434, 0.011485, 0.011365, 0.011469, 3910749.0, None),
        (1793472780000, 0.011469, 0.011469, 0.011392, 0.011416, 3525588.0, None),
        (1793472840000, 0.011419, 0.01147, 0.011397, 0.01146, 2099568.0, None),
        (1793472900000, 0.01146, 0.011502, 0.011439, 0.011495, 4242776.0, None),
        (1793472960000, 0.011495, 0.011602, 0.01149, 0.011553, 5268610.0, None),
        (1793473020000, 0.011551, 0.011571, 0.011497, 0.011497, 3158533.0, None),
        (1793473080000, 0.0115, 0.011508, 0.011414, 0.011427, 2720269.0, None),
        (1793473140000, 0.011427, 0.011524, 0.011424, 0.011495, 4196513.0, None),
        (1793473200000, 0.011495, 0.011645, 0.011478, 0.011643, 9044683.0, None),
        (1793473260000, 0.011645, 0.011665, 0.011592, 0.011633, 5658089.0, None),
        (1793473320000, 0.011634, 0.011663, 0.011558, 0.011636, 6581949.0, None),
        (1793473380000, 0.011635, 0.011639, 0.011567, 0.011604, 3743654.0, None),
        (1793473440000, 0.011604, 0.011621, 0.011563, 0.011582, 2674375.0, None),
        (1793473500000, 0.011582, 0.011623, 0.011568, 0.011575, 2124856.0, None),
        (1793473560000, 0.011579, 0.01158, 0.011486, 0.011512, 3290961.0, None),
        (1793473620000, 0.011508, 0.011523, 0.011467, 0.011503, 2332582.0, None),
        (1793473680000, 0.011503, 0.011563, 0.011471, 0.011546, 3195403.0, None),
        (1793473740000, 0.011545, 0.011551, 0.011522, 0.011527, 1021605.0, None),
        (1793473800000, 0.011526, 0.011677, 0.01152, 0.011669, 3869669.0, None),
        (1793473860000, 0.011663, 0.011663, 0.011586, 0.011592, 2906401.0, None),
        (1793473920000, 0.011594, 0.011628, 0.011584, 0.011599, 1539797.0, None),
        (1793473980000, 0.011596, 0.011596, 0.011527, 0.011556, 2642514.0, None),
        (1793474040000, 0.011558, 0.011651, 0.011554, 0.01163, 3024069.0, None),
    ),
    '5m': (  # c5444727eb4a7b1fc70658d6789df8d97e2be837d35244272469f076c7cc272c
        (1793471400000, 0.011912, 0.011969, 0.011762, 0.011803, 35160886.0, 417272.007581),
        (1793471700000, 0.011804, 0.011897, 0.011746, 0.011774, 24252075.0, 286503.099803),
        (1793472000000, 0.011775, 0.011783, 0.011282, 0.011391, 55393757.0, 639385.557433),
        (1793472300000, 0.011389, 0.011542, 0.011253, 0.01137, 40358678.0, 459953.345347),
        (1793472600000, 0.01137, 0.011485, 0.011317, 0.01146, 20230911.0, 230891.35771),
        (1793472900000, 0.01146, 0.011602, 0.011414, 0.011495, 19586701.0, 225248.441898),
        (1793473200000, 0.011495, 0.011665, 0.011478, 0.011582, 27702750.0, 321227.132153),
        (1793473500000, 0.011582, 0.011623, 0.011467, 0.011527, 11965407.0, 138012.447443),
        (1793473800000, 0.011526, 0.011677, 0.01152, 0.01163, 13982450.0, 162222.363751),
    ),
    '15m': (  # a84b529fb24052fa1c5fd44f7530d87015a68dc99bd036655c86e37fc937973f
        (1793471400000, 0.011912, 0.011969, 0.011282, 0.011391, 114806718.0, 1343160.664817),
        (1793472300000, 0.011389, 0.011602, 0.011253, 0.011495, 80176290.0, 916093.144955),
        (1793473200000, 0.011495, 0.011677, 0.011467, 0.01163, 53650607.0, 621461.943347),
    ),
    '1h': (  # 6cdba17d1fc538e0a03181051ef817fbd9fb816cfbec7540eb07dd84736fbe12
        (1793469600000, 0.011475, 0.01239, 0.011253, 0.011495, 567252799.0, 6690715.795853),
    ),
}


def exact_ake_sweep_plan(*, cached=False, failed_refresh=False):
    from archived_routes import Sweep
    from causal_bars import CausalBars, ClosedBar, FIVE, HOUR, MINUTE, QUARTER
    from c11_native_rules import paper_entry, archived_buffered_liquidation
    from entry_verdict_receipt import ORDER_FACT
    from freqtrade.persistence import Trade
    from native_candles import NativeCandles
    from native_worker import PaperBot
    from runtime_facts import EntryClock
    from slot_mark import SingleWalletSlots
    import math

    E=1793474100000
    now=E+1000
    pair='AKE/USDT:USDT'
    symbol='AKEUSDT'
    store=CausalBars(':memory:')
    journal=SingleWalletSlots({})
    journal.ready=True
    price=.01163
    calls=[]
    from pathlib import Path
    tape = None
    if Path('/c11-history-public').is_dir():
        from ake_native_archive_tape import market_window, historical_usd_ratio
        from decimal import Decimal
        tape = {
            key:market_window(key,rows[0][0],rows[-1][0] + width,now)
            for key,width in (('1m',MINUTE),('5m',FIVE),('15m',QUARTER),('1h',HOUR))
            for rows in (AKE_CANDLES[key],)
        }
        for key, original in AKE_CANDLES.items():
            got=tuple(r[:-1]+(None,) for r in tape[key]) if key=='1m' else tape[key]
            assert got==original, ('C11_AKE_SOURCE_CANDLE_DIVERGENCE',key)
        first = historical_usd_ratio(1793472900000,now)
        assert first is not None and first > Decimal('.20')
        before = historical_usd_ratio(1793472600000,now)
        assert before is not None and before < Decimal('.20')
        try:
            market_window('1m', E,E+MINUTE,now)
        except ValueError as e:
            assert str(e)=='C11_HISTORY_CANDLE_LOOKAHEAD_OR_OFF_GRID'
        else:
            raise AssertionError('C11_AKE_SOURCE_FUTURE_CANDLE_READ')
    candles=AKE_CANDLES if tape is None else tape
    tiers=tuple(dict(minNotional=lo,maxNotional=hi,maxLeverage=lev,
                     maintenanceMarginRate=rate,maintAmt=cum)
                 for lo,hi,lev,rate,cum in ((0,10000,10,.05,0),
                     (10000,50000,5,.1,500),(50000,100000,4,.125,1750),
                     (100000,250000,3,.1667,5920),(250000,2500000,2,.25,26745),
                     (2500000,5000000,1,.5,651745)))
    def fetch(params):
        calls.append(params)
        if failed_refresh:raise Refused('C11_PUBLIC_KLINE_RESPONSE')
        t,o,h,l,c,v,q=candles['1h'][0]
        return [[t,str(o),str(h),str(l),str(c),str(v),t+HOUR-1,str(q)]]
    market=dict(symbol=pair,active=True,linear=True,swap=True,settle='USDT',quote='USDT',
                contractSize=1,limits={'cost':{'max':None}},info={'filters':[
                    dict(filterType='LOT_SIZE',stepSize='1',minQty='1',maxQty='90000000'),
                    dict(filterType='MARKET_LOT_SIZE',stepSize='1',minQty='1',maxQty='40000000'),
                    dict(filterType='PRICE_FILTER',tickSize='0.000001'),
                    dict(filterType='MIN_NOTIONAL',notional='5')]})
    candidate=N(symbol=symbol,generation=17,expires_ns=99)
    p=object.__new__(StandalonePolicy)
    p.slots=journal
    p.bars=store
    p.candles=NativeCandles(store)
    p.facts=N(entry_clock=lambda *_:EntryClock(pair,E,price,E+MINUTE,True))
    bot=N(policy=p,exchange=N(markets={pair:market},_leverage_tiers={pair:tiers},
                            _api=N(fapiPublicGetKlines=fetch)),
          wallets=N(get_total_stake_amount=lambda:1000.,get_available_stake_amount=lambda:1000.),
          _sweep_offer=Sweep(symbol,1793472900000,1793473200000,E,price,None),
          feed=N(candidate=lambda _:candidate),observed_ranked=lambda x:x is candidate)
    try:
        for key,w in (('1m',MINUTE),('5m',FIVE),('15m',QUARTER),('1h',HOUR)):
            if w==HOUR and not cached:continue
            store.record(symbol,w,tuple(ClosedBar(t,t+w,o,h,l,c,v,0. if q is None else q)
                                         for t,o,h,l,c,v,q in candles[key]))
        token=ORDER_FACT.set(reason := [None])
        try:
            with patch('time.time_ns',return_value=now*1000000), \
                 patch('time.monotonic_ns',return_value=1), \
                 patch.object(Trade,'get_open_trades',return_value=[]):
                facts,features=PaperBot.supplement_inputs(bot,pair)
            boundary=E//HOUR*HOUR
            assert calls==[dict(symbol=symbol,interval='1h',startTime=boundary-2*HOUR,
                                endTime=boundary-1,limit=2)]
            if facts is None:
                return reason[0]
            assert facts.structure40 and facts.reduce_to_half and features['scope'].end_ms==E
            assert facts.q5==162222.363751
            assert facts.q1h==(None if failed_refresh and not cached else 6690715.795853)
            plan=paper_entry(facts,slots=journal,buffered_liquidation=archived_buffered_liquidation)
            assert plan.quantity==64981. and math.isclose(plan.stake,151.145806,abs_tol=1e-9), (
                f'C11_AKE_APPROVED_ARCHIVE_SIZE_MISMATCH expected=(64981,151.145806) actual={plan}')
            assert (plan.price,plan.stop)==(.01163,.010933)
            return plan
        finally:
            ORDER_FACT.reset(token)
    finally:
        store.db.close()


ake_order=exact_ake_sweep_plan()
assert exact_ake_sweep_plan(cached=True,failed_refresh=True)==ake_order
assert exact_ake_sweep_plan(failed_refresh=True)==ake_order
print('C11_APPROVED_ARCHIVE_AKE_SWEEP_NATIVE_ORDER_PLAN_MATCHES')
from pathlib import Path
if Path('/c11-history-public').is_dir():
    print('C11_HOSTED_PUBLIC_AKE_CANDLES_REACH_NATIVE_SWEEP_SIZING')


def late_closed_minute_prior_hour_case(case, late=True):
    from causal_bars import CausalBars, ClosedBar, FIVE, HOUR, MINUTE, QUARTER
    from c11_primary_decision_seam_v1.primary_seam import Scope
    from entry_verdict_receipt import ORDER_FACT
    from freqtrade.persistence import Trade
    from runtime_facts import EntryClock
    e=1796561100000
    hour=e//HOUR*HOUR
    now=e+(892482 if late else 8000)
    expiry=e+(QUARTER if late else MINUTE)
    p=object.__new__(StandalonePolicy)
    p.slots=N(ready=True)
    p.bars=bars=CausalBars(':memory:')
    bot=N(exchange=N(),wallets=N(get_total_stake_amount=lambda:1000.,
                                get_available_stake_amount=lambda:1000.))
    bar=lambda t,w,asof,quote:ClosedBar(t,asof,.9229,.93,.91,.9229,25.,quote)
    try:
        rows=tuple(bar(t,MINUTE,now+1 if case=='future' and i==59 else now-1,10+i)
                   for i,t in enumerate(range(hour-HOUR,hour,MINUTE))
                   if not (case=='missing' and i==40))
        bars.record('MAGICUSDT',MINUTE,rows)
        for width,count in ((MINUTE,30),(FIVE,1)):
            bars.record('MAGICUSDT',width,tuple(bar(t,width,now-1,100.)
                         for t in range(e-count*width,e,width)))
        if case=='native':
            bars.record('MAGICUSDT',HOUR,(bar(hour-HOUR,HOUR,now-1,4567.),))
        with patch('time.time_ns',return_value=now*1000000), \
             patch('standalone_policy.structure40',return_value=('NO_STRUCT40',0.)), \
             patch('standalone_policy.archived_half',return_value=False), \
             patch('standalone_policy.market_meta',return_value=({},())), \
             patch.object(Trade,'get_open_trades',return_value=[]):
            features={'scope':Scope('MAGICUSDT',e),'valid_until_ms':expiry}
            token=ORDER_FACT.set(reason:=[None])
            try:
                f=p.entry_facts(bot,'MAGIC/USDT:USDT',features,
                    entry_clock=EntryClock('MAGIC/USDT:USDT',e,.9229,expiry,True))
            finally:
                ORDER_FACT.reset(token)
        # Reconstruction may be read-only; never re-label a cached venue 1h row.
        assert bool(bars.range('MAGICUSDT',HOUR,hour-HOUR,hour,now))==(case=='native')
        return (f.q1h if f else None),reason[0]
    finally:
        bars.db.close()


magic_hour=late_closed_minute_prior_hour_case('complete')
assert magic_hour==(2370.,None), (
    'C11_LATE_MAGIC_EXACT_CLOSED_HOUR_PROJECTION_NOT_USED',
    'expected 2370 quote from already admitted prior-hour minutes', 'actual', magic_hour)
assert late_closed_minute_prior_hour_case('native')==(4567.,None)
assert late_closed_minute_prior_hour_case('missing')==(None,None)
assert late_closed_minute_prior_hour_case('future')==(None,None)
assert late_closed_minute_prior_hour_case('complete',late=False)==(None,None)
print('C11_RETAINED_LATE_ENTRY_PRIOR_HOUR_FROM_EXACT_ADMITTED_MINUTES')
