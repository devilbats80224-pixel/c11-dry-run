"""Reported mature holding refusal is the first actual native input cause."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace as N
from unittest.mock import patch
h=Path(__file__).parent
sys.path[:0]=[str(h/'source/c11_owned_modules'),str(h/'source/c11_worker'),
              str(h/'source/c11_worker/ports'),str(h/'source/c11_worker/sizing'),str(h.parent/'native_ccxt_projection')]
from causal_bars import CausalBars,ClosedBar,MINUTE as M,QUARTER as Q  # noqa:E402
from causal_exit_basis import Holding  # noqa:E402
from c11_native_rules import PositionFacts,archived_buffered_liquidation  # noqa:E402
from entry_verdict_receipt import ORDER_FACT,unavailable_order_fact  # noqa:E402
from runtime_facts import NativeEvidence  # noqa:E402
from live_signal_evidence import RuntimeRouteEvidence  # noqa:E402

E=900*Q
PAIR='CUSTODY/USDT:USDT'
SYMBOL='CUSTODYUSDT'
ENTER=E-90*M

def case(mode):
    store=CausalBars(':memory:')
    market={'id':SYMBOL}
    meta,tiers={'tick':.01},({'minNotional':0,'maintAmt':0.,'maintenanceMarginRate':.005},)
    sized=archived_buffered_liquidation(N(price=100.,meta=meta,tiers=tiers),10.,200.)
    trade=N(id=7,pair=PAIR,amount=10.,open_rate=100.,initial_stop_loss=94.,funding_fees=0.,
            orders=(N(order_id='synthetic-native-custody',ft_order_side='buy'),),
            is_open=True,is_short=False,has_open_orders=False)
    plan=Holding.start(ENTER,100.,94.)
    plan=replace(plan,old=replace(plan.old,last_E=E),atr=replace(plan.atr,last_E=E))
    if mode in ('late-minute','missing-original-feature'):
        plan=replace(plan,old=replace(plan.old,last_E=E-M),atr=replace(plan.atr,last_E=E-M))
    if mode=='prior-stop':
        plan=replace(plan,blocked='UNSETTLED_ORIGINAL_ARMED_TRAIL_INTRABAR')
    tw=100 if mode=='wrong-binding' else trade.id
    binding=sha256(json.dumps([tw,PAIR,trade.orders[0].order_id,ENTER,10.,100.,94.,sized,.01,None],
                              allow_nan=False).encode()).hexdigest()
    with store.db:
        store.db.execute('CREATE TABLE c11_holding (trade_id INTEGER PRIMARY KEY,binding TEXT,payload TEXT)')
        store.db.execute('INSERT INTO c11_holding VALUES (?,?,?)',(trade.id,binding,plan.pack()))
    if mode!='missing-mark':
        store.record(SYMBOL,M,(ClosedBar(E-M,E+M+1 if mode=='late-minute' else E+1,
                                             101.,102.,100.,101.,1.,101.),))
    journal=N(owns=lambda _:True,confirmed_holding=lambda *_:True,supplement_episode=lambda _:None)
    execution=N(bars=store,candles=N(query=lambda *_a,**_k:None))
    evidence=NativeEvidence(execution,lambda *_:(meta,tiers))
    evidence.campaign_entry=lambda _: (ENTER,10.)
    evidence.risk_replay_start=lambda *_:ENTER
    evidence.features=N(read_original_clock=lambda *_:None)
    execution.facts=evidence
    def forbidden(*_):
        raise AssertionError('C11_INVARIANT_DIAGNOSTIC_MUST_NOT_SEND_ORDER')
    worker=N(native_paper_exchange=lambda:True,exchange=N(markets={PAIR:market}),
             entry_journal=journal,policy=execution,config={'dry_run':True},
             campaign=lambda _:None,hard_guard=N(trim_can_resume=lambda _:True),
             execute_trade_exit=forbidden)
    route=RuntimeRouteEvidence(None)
    read=route.holding
    worker.archived_routes=N(evidence=route)
    if mode.startswith('known-late') and mode!='known-late-no-snapshot':
        with patch('time.time_ns',return_value=(E+11_000)*1_000_000):
            assert route.exit(worker,trade,E) is not None, 'C11_ENTRY_SIZING_FIXTURE_NO_EXACT_EXIT_STATE'
    if mode in ('known-late-ahead','known-late-pending','known-late-changed-size'):
        plan=replace(plan,old=replace(plan.old,last_E=E+10*M),atr=replace(plan.atr,last_E=E+10*M))
        with store.db:
            store.db.execute('UPDATE c11_holding SET payload=? WHERE trade_id=?',(plan.pack(),trade.id))
    if mode=='known-late-pending':
        trade.has_open_orders=True
    if mode=='known-late-changed-size':
        trade.amount=9.
    bucket=[None]
    token=ORDER_FACT.set(bucket)
    try:
        as_of=E+(Q if mode=='known-late-expired' else 663_437 if mode.startswith('known-late')
                 else M+10_000 if mode=='late-minute' else 11_000)
        with patch('time.time_ns',return_value=as_of*1_000_000):
            if mode=='late-minute':
                # Test the old risk path's original-observation cutoff directly.
                result=route.exit(worker,trade,E)
            else:
                result=evidence.position_state(worker,trade,E)
    finally:
        if result is None:
            unavailable_order_fact('ENTRY_FACTS_INCUMBENT_UNAVAILABLE')
        ORDER_FACT.reset(token)
    with patch('time.time_ns',return_value=(E+663_437)*1_000_000):
        if mode in ('known-late','known-late-ahead'):
            assert read.read(worker,trade,E) is None, 'C11_EXPIRED_EXIT_BECAME_ACTIONABLE'
    want={'prior-stop':'ENTRY_FACTS_INCUMBENT_PRIOR_EXIT_UNSETTLED',
          'wrong-binding':'ENTRY_FACTS_INCUMBENT_HOLDING_BINDING_MISMATCH',
          'missing-mark':'ENTRY_FACTS_INCUMBENT_CURRENT_MARK_UNAVAILABLE',
          'missing-original-feature':'ENTRY_FACTS_INCUMBENT_ORIGINAL_FEATURE_UNAVAILABLE',
          'late-minute':'ENTRY_FACTS_INCUMBENT_ORIGINAL_MINUTE_LATE',
          'known':None,'known-late':None,'known-late-ahead':None,
          'known-late-no-snapshot':'ENTRY_FACTS_INCUMBENT_ENTRY_CLOSE_UNAVAILABLE',
          'known-late-pending':'ENTRY_FACTS_INCUMBENT_UNAVAILABLE',
          'known-late-changed-size':'ENTRY_FACTS_INCUMBENT_ENTRY_CLOSE_UNAVAILABLE',
          'known-late-expired':'ENTRY_FACTS_INCUMBENT_ENTRY_CLOSE_UNAVAILABLE'}[mode]
    assert (type(result) is PositionFacts,bucket[0])==(want is None,want), (
        'C11_INCUMBENT_FIRST_CAUSE_NOT_REPORTED',mode,want,bucket[0])
    if type(result) is PositionFacts:
        assert (result.quantity,result.mark,result.entry,result.initial_stop)==(10.,101.,100.,94.)
    assert store.db.execute('SELECT payload FROM c11_holding WHERE trade_id=?',(trade.id,)).fetchone()==(plan.pack(),)
    store.db.close()

modes=('prior-stop','wrong-binding','missing-original-feature','late-minute','missing-mark','known',
       'known-late','known-late-ahead','known-late-no-snapshot','known-late-pending','known-late-changed-size',
       'known-late-expired')
for mode in (sys.argv[1:] or modes):
    case(mode)
print('C11_ENTRY_INCUMBENT_FIRST_EXACT_DENIAL_DISTINGUISHED_WITHOUT_ROUTE_CHANGE')
