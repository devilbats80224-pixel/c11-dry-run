from dataclasses import replace
from types import SimpleNamespace as N
from unittest.mock import patch
from causal_bars import MINUTE, QUARTER
from causal_exit_basis import Holding, CausalExitBasis, HOUR_GAP
from live_signal_evidence import RuntimeRouteEvidence
from runtime_facts import PaperSizingRouteEvidence
from route_worker import ArchivedRoutes
import sqlite3, time, tempfile
from pathlib import Path

E=10000*QUARTER
trade=N(id=7,pair="CUSTODY/USDT:USDT",amount=10.,open_rate=100.,initial_stop_loss=94.,
        funding_fees=0.,orders=[N(order_id="synthetic")],is_open=True,is_short=False,has_open_orders=False)
held=Holding.start(E-90*MINUTE,100.,94.)
held=replace(held,old=replace(held.old,last_E=E,passed_stage=96.),atr=replace(held.atr,last_E=E))
basis=CausalExitBasis(trade.id,trade.pair,E-90*MINUTE,E,held,101.,())
temporary=tempfile.TemporaryDirectory()
f=Path(temporary.name)/'isolated-priority.sqlite'
c=sqlite3.connect(f,timeout=.18)
l=sqlite3.connect(f)
c.execute('PRAGMA synchronous=FULL')
with c:
 c.execute('CREATE TABLE c11_holding (trade_id INTEGER PRIMARY KEY,binding TEXT,payload TEXT)')
 c.execute('INSERT INTO c11_holding VALUES (?,?,?)',(trade.id,'fixture',held.pack()))
opening=[E,'95',None,None,None,None,E+MINUTE-1,None,1]
bot=N(config={'dry_run':True},native_paper_exchange=lambda:True,entry_journal=N(owns=lambda t:True),
      hard_guard=N(trim_can_resume=lambda _:True),campaign=lambda t:None,
      exchange=N(markets={trade.pair:{'id':'CUSTODYUSDT'}},_api=N(fapiPublicGetKlines=lambda _: [opening]),get_rate=lambda *a,**kw:95.),
      policy=N(bars=N(db=c),facts=N(campaign_entry=lambda t:(E-90*MINUTE,10.))))
def run(cls):
    reader=cls(None)
    reader.holding.read=lambda *_: basis
    start=time.monotonic_ns()
    def clock():
        return (E+MINUTE-80)*1_000_000 + (time.monotonic_ns()-start)
    with patch('time.time_ns',side_effect=clock):
        out=ArchivedRoutes(reader).exit_order(bot,trade)
    return (out.reason if out else None,(time.monotonic_ns()-start)/1e6),reader
l.execute('BEGIN IMMEDIATE')
print('sqlite mode and timeout',c.execute('PRAGMA journal_mode').fetchone(),c.execute('PRAGMA busy_timeout').fetchone())
old,_=run(RuntimeRouteEvidence)
candidate,r=run(PaperSizingRouteEvidence)
print('baseline',old,'candidate',candidate)
assert old[0]==HOUR_GAP and old[1]<80
assert candidate[0]==HOUR_GAP and candidate[1]<80, ('C11_OPTIONAL_SNAPSHOT_SUPPRESSED_PROTECTION',candidate)
# Neither contender protection waits for the optional write lock.
candidate2,_=run(PaperSizingRouteEvidence)
assert candidate2[0]==HOUR_GAP and candidate2[1]<80
with patch('time.time_ns',return_value=(E+59_950)*1_000_000):
    s=time.monotonic_ns()
    r.flush_entry_sizing_after_protection(bot)
    assert time.monotonic_ns()-s<80_000_000
    assert c.execute('PRAGMA busy_timeout').fetchone()==(180,)
l.rollback()
with patch('time.time_ns',return_value=(E+59_980)*1_000_000):
    r.flush_entry_sizing_after_protection(bot)
    row=c.execute('SELECT observed_ms,mark FROM c11_incumbent_entry_close').fetchone()
    assert E<=row[0]<E+MINUTE and row[1]==101.
    r.exit(bot,trade,E)
    r.flush_entry_sizing_after_protection(bot)
    assert c.execute('SELECT observed_ms,mark FROM c11_incumbent_entry_close').fetchone()==row
print('C11_OPTIONAL_SNAPSHOT_STORAGE_YIELDS_TO_ALL_NATIVE_PROTECTION')
