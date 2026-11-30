"""Bounded historical discovery from exchange bytes; no expected order injected."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
import linecache
import sys
from pathlib import Path
from struct import pack
from types import SimpleNamespace as N
from unittest.mock import patch

from ake_native_archive_tape import ROOT, SYMBOL, METRICS, historical_usd_ratio, market_window
from archived_routes import sweep_offer
from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER
from closed_oi_value import DAY
from historical_public_inputs import kline_day, oi_day
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore

# Exact archived OHLCV day digests (big-endian epoch ms and five float64s).
# Warmup is input only. It never opens positions or consumes order capacity.
WARM = {
    '2026-10-02':'8b1a9c49925d71a66551b17698c3a92c2f2d718a7e1031270dec293b98f0941c',
    '2026-10-03':'35219febd68d9fc3812040b3c88998e3d9e650b842e4995840242b1b998186cb',
    '2026-10-04':'4dde739977f25c3999b2843ac6afcac24e529789934c177443bf886e913db409',
    '2026-10-05':'a8b993e7769da15f9dc708cf1878d515a17894b8e68a5e6a50bb75783230da7c',
    '2026-10-06':'ea31a877ad3fa897b3a07d5eee3d3fa99bc5a4328d857fb23088694914f11dc4',
    '2026-10-07':'e27090445ad614c222f1efde8fc6177dd64ee3f128efcedcb7473f488f618a7d',
    '2026-10-08':'ad96ae657758a8e055055d1edfda727aa409307e9eccc3525ee3bbd166ed4cf2',
    '2026-10-09':'5ae03ec64ce24a5220012c5f634bee9783c280f4d26b62c1829bdbb2a525f01f',
    '2026-10-10':'f96b1fd1284da04a66ca05310b91713f021fc6758ce6f626ef877a92de0e2e69',
    '2026-10-11':'ee860db72bfbe0dc13d3955aafe6e9d931950c47716efa7374cdd2f020354f1a',
    '2026-10-12':'43955e7b69772cbaa67b2db2dec2d9d1ac5466ebfffa4b5f23016ea103915ad9',
    '2026-10-13':'3268b2bb9e32597c035d9e226701acd591b7d66c09dc471c3c7eee27fbc3a08a',
    '2026-10-14':'2b93602dff50de45a4f92daf3db9036f1e1e4077a4121ecbbc04f6504a973e63',
    '2026-10-15':'babc6c033180f0ffb6468a36733b782b41ffd64b059e8da805bab65f33122008',
    '2026-10-16':'820e683650b3556b26a074b51d7d0818a5f509080386b82dac2a870ec19e0a61',
    '2026-10-17':'5f484c245a25a35f622d294450732867afcf104c8a5cc4858a03e8769947c398',
    '2026-10-18':'56685a2849f9ab177fd21fbdd0975a7c06e74c45d3c4124f68f4a71c654a35ff',
    '2026-10-19':'cf8a78900712da91a5e28f5639e69a50eae8696286ec9ff2e29f3c7769f973a3',
    '2026-10-20':'3ae9f68cd70cc0fbed0f3943670e749553a6439590e14b165fe73e577d9a24d5',
    '2026-10-21':'a866e77e4f9385133c6a0a2cbf35ebeaff1069a44f38740dd05a1763a10f799d',
    '2026-10-22':'e7ad6648485608cd6ae5e3a438657b35ee3b3f6a107f00b5b62356c299d081c5',
    '2026-10-23':'e439b4a257c1531230c146a5d541a35791746e7f3e4fd839ef9cc4dd6234bf93',
    '2026-10-24':'83894b4e1d0c000f7ff267124377e9105624095ec93b61ded5d4aedec7298e61',
    '2026-10-25':'58857ebcb0114e87a4525ccb1a852b020405446c3d5f9d71a5690d0fec6b9b18',
    '2026-10-26':'ef8f904af81de39fcc773c540bdba593daa10564d1a6a7470f70fc7ba948851c',
    '2026-10-27':'b333696d08be381ffcdce2040b736f0d34e515f75e9e6b41e3da06261a858aee',
    '2026-10-28':'a65fb6b3073009458463608f4ffc271a3bc83f857274f844cd1b65a2c53dff7b',
    '2026-10-29':'816da53675dacbc6bf76c3fb204fd751090af19f5e45293fd2f566985e8de1d9',
    '2026-10-30':'c7d8a07f9cd3caa9682e6445c14cd92ec67832bb8df52caceb48ca6a24cac7e6',
    '2026-10-31':'7616c29a9353646ce3748da48c01b65b3c7619f88a3a327993bf3c4826f25eff',
}
# Binance exchangeInfo archive b2be0b98752dce9688beec43740327afda89a03417bcda19f3ce9087c9b2624b.
LISTING = 1758889800000
TAIPEI_FIRST_NOV = 1793462400000
CROSS = 1793472900000
BOUNDARY = 1793473200000
EXPECTED = 1793474100000
PAIR = 'AKE/USDT:USDT'


def market_minutes():
    bars = []
    for key, expected in WARM.items():
        p = ROOT / f'{SYMBOL}-1m-{key}.zip'
        blob = p.read_bytes()
        rows = list(kline_day(blob,sha256(blob).hexdigest(),SYMBOL,'1m',date.fromisoformat(key)))
        check = sha256()
        for opened, closed, *values in rows:
            record = tuple(map(float,values))
            check.update(pack('>q5d',opened,*record[:5]))
            bars.append(ClosedBar(opened,closed,*record))
        assert len(rows)==1440 and check.hexdigest()==expected, (
            'C11_AKE_HISTORICAL_WARM_INPUT_MISMATCH',key,len(rows),check.hexdigest())
    assert all(a.open_ms+MINUTE==b.open_ms for a,b in zip(bars,bars[1:])), 'C11_AKE_WARM_GRID_GAP'
    return bars


def explain_sweep(ev, bot, pair, wall):
    """Do not replace the decision: capture the actual branch at its return."""
    route = ev.sweep.__func__.__code__
    output = {}
    def trace(frame,event,value):
        if event=='call':
            return trace if frame.f_code is route else None
        if event=='return' and value is None:
            v=frame.f_locals
            output.update(line=frame.f_lineno, statement=linecache.getline(route.co_filename,frame.f_lineno-1).strip(),
                          onset=v.get('start'), missing_oi=len(v.get('missing',())),
                          minute_bars=len(v.get('r1',())), native_fives=len(v.get('r5',())),
                          quarter_bars=len(v.get('r15',())), alternatives=v.get('alternate'),
                          raw_nw5_in_episode=sum(x in v.get('raw5',()) for x in v.get('eligible',())),
                          nw15_in_episode=sum(x in v.get('long15',()) for x in v.get('eligible',())),
                          pulse_count=len(v.get('found',())))
        return trace
    previous=sys.gettrace()
    sys.settrace(trace)
    try:
        basis=ev.sweep(bot,pair,wall)
    finally:
        sys.settrace(previous)
    return basis,output


def recover_owned_gaps(store, oi, minutes, now, gaps, expected):
    """Real owner plans, authorizes, persists, then stops at covered history."""
    from native_primary_lane import NativePrimaryLane
    from closed_minute_basis import project_closed_minutes
    published = N(symbol=SYMBOL,pair=PAIR,generation=11,boundary=EXPECTED,origin=LISTING)
    exchange = {r.open_ms:r for r in minutes}
    wire=[]
    active=[True]

    class Wire:
        def __init__(self,authorize):
            self.authorize=authorize
            self.job=None

        def offer(self,job):
            assert self.authorize(job), 'C11_AKE_OWNER_OFFER_NOT_AUTHORIZED'
            assert self.job is None
            self.job=job
            wire.append((job.start,job.stop))
            return True

        def tick(self):
            if self.job is None:
                return None
            j,self.job=self.job,None
            reply=[]
            for t in range(j.start,j.stop,MINUTE):
                row=exchange[t]
                assert row.received_ms<=now[0], 'C11_AKE_ARCHIVE_REQUEST_SAW_FUTURE'
                reply.append([t,str(row.op),str(row.high),str(row.low),str(row.close),
                              str(row.volume),t+MINUTE-1,str(row.quote),1,'0','0','0'])
            return j,(now[0]-1,now[0],reply)

        def close(self):
            pass
    runner=N(wall=lambda:now[0],closed=False,
             queue=N(protection_due=lambda:False,inflight={}))
    test_bot=N(config={'dry_run':True},position_observer=N(store=oi))
    owner=N(store=store,run=runner,worker=N(freqtrade=test_bot),
            tap=N(current=lambda f:f is published and active[0]),
            minute_admission=N(cycle_headroom=lambda:True))
    lane=NativePrimaryLane(owner,Wire)
    try:
        assert all(not project_closed_minutes(store,SYMBOL,QUARTER,g,g+QUARTER,now[0]) for g in gaps)
        for _ in range(3):
            lane.tick_sweep_history((published,),lambda:True)
            lane.pending.drain(lane.complete)
        assert wire==expected, ('C11_AKE_AUTOFILL_FIRST_DIVERGENCE',
            'expected exactly missing intervals, contiguous minutes share a page',expected,'actual requests',wire)
        assert all(project_closed_minutes(store,SYMBOL,QUARTER,g,g+QUARTER,now[0]) for g in gaps)
        active[0]=False
        lane.tick_sweep_history((published,),lambda:True)
        assert wire==expected
        print('C11_AKE_AUTOMATIC_WARM_GAPS_PERSISTED_AND_STOPPED',
              'minutes_by_request',[(b-a)//MINUTE for a,b in wire],flush=True)
    finally:
        lane.close()


def discovery(*, recover=False, contiguous_quarters=1):
    assert TAIPEI_FIRST_NOV < CROSS < BOUNDARY < EXPECTED
    minutes = market_minutes()
    newest, older = EXPECTED-900*QUARTER, EXPECTED-950*QUARTER
    gaps=(newest,older) if recover else ()
    expected=[(g,g+QUARTER) for g in gaps]
    if contiguous_quarters>1:
        # Archive one 45-minute gap or a true gap larger than a single page.
        # Exact expected windows are independent assertions, not the planner.
        gaps=(*gaps,*(newest-i*QUARTER for i in range(1,contiguous_quarters)))
        assert contiguous_quarters in (3,40)
        if contiguous_quarters==3:
            expected=[(newest-2*QUARTER,newest+QUARTER),(older,older+QUARTER)]
        else:
            # 600 missing minutes => 495 + 105, plus independent 15.
            expected=[(newest-32*QUARTER,newest+QUARTER),
                      (newest-39*QUARTER,newest-32*QUARTER),(older,older+QUARTER)]
    raw = {}
    for day,pin in METRICS.items():
        f=ROOT/f'{SYMBOL}-metrics-{day}.zip'
        raw.update(oi_day(f.read_bytes(),pin,SYMBOL,day))
    oi = ObserverStore(':memory:')
    store = CausalBars(':memory:')
    AtrErCheckpoint(store)
    now=[CROSS-1]
    def no_external(*_):
        raise AssertionError('C11_HISTORICAL_DISCOVERY_ATTEMPTED_NETWORK')
    lane = AutoColdAdmission(lambda: now[0],no_external)
    fact=N(symbol=SYMBOL,pair=PAIR,origin=LISTING,boundary=BOUNDARY)
    owner=N(store=store, check_store=lambda:None, tap=N(current=lambda f:f is fact),
            cold_delivery_window=lambda:True,cold_delivery_allows=lambda f:f is fact)
    bot=N(exchange=N(markets={PAIR:dict(id=SYMBOL,info={'onboardDate':LISTING})}),
          position_observer=N(store=oi),policy=N(bars=store))
    # For this one-symbol historical case, rank eligibility is reconstructed
    # from known USD values. The live rank/authorization path is not invoked.
    bot.feed=N(candidate=lambda _p:None)
    bot.observed_ranked=lambda f:f is bot.feed.candidate(PAIR)
    ev=RuntimeRouteEvidence(None)
    try:
        idx=0
        known=set()
        offers=[]
        for e in range(CROSS-FIVE,EXPECTED+FIVE,FIVE):
            now[0]=e+1000
            start=idx
            while idx<len(minutes) and minutes[idx].received_ms<=e:
                idx+=1
            store.record(SYMBOL,MINUTE,tuple(r for r in minutes[start:idx]
                if not any(g<=r.open_ms<g+QUARTER for g in gaps)))
            assert not store.range(SYMBOL,MINUTE,e,e+MINUTE,now[0]), 'C11_AKE_FUTURE_MINUTE_VISIBLE'
            for t in (e-FIVE-DAY,e-FIVE):
                if t not in known:
                    body=json.dumps([{'symbol':SYMBOL,'timestamp':t,'sumOpenInterestValue':str(raw[t])}]).encode()
                    # Separate archive-visible time from real live HTTP receipts.
                    oi.record_usd_oi(SYMBOL,t,t,now[0],now[0],body)
                    known.add(t)
            ratio=historical_usd_ratio(e,now[0])
            assert ratio is not None
            candidate=N(symbol=SYMBOL) if ratio>=Decimal('.20') else None
            bot.feed.candidate=lambda _p,c=candidate:c
            if e==CROSS:
                assert lane.offer_retained(owner,fact)=='AUTO_RETAINED_MINUTES_QUEUED', 'C11_AKE_WARM_NOT_QUEUED'
                lane.tick(owner,prepare_only=True)
                lane.active[2].result(timeout=45)
                lane.tick(owner,ready_only=True)
                assert store.contract_segment(SYMBOL,LISTING,now[0]) is not None, 'C11_AKE_WARM_NOT_INSTALLED'
            if candidate is None:
                assert ev.sweep(bot,PAIR,now[0]) is None, 'C11_AKE_NEGATIVE_OI_OFFERED'
                continue
            # Read copied *closed*, independently pinned native fives where
            # needed for sizing/quote; the 15m primary continues from minutes.
            fives=market_window('5m',e-6*FIVE,e,now[0])
            store.record(SYMBOL,FIVE,tuple(ClosedBar(t,t+FIVE,*x) for t,*x in fives))
            with patch('live_signal_evidence.now_ms',return_value=now[0]):
                if recover and e==EXPECTED:
                    assert ev.sweep(bot,PAIR,now[0]) is None, 'C11_AKE_AUTOFILL_NEGATIVE_NOT_REPRODUCED'
                    recover_owned_gaps(store,oi,minutes,now,gaps,expected)
                basis,information=explain_sweep(ev,bot,PAIR,now[0])
                proposal=sweep_offer(basis)
            offers.append((e,proposal))
            print('C11_AKE_HISTORICAL_DISCOVERY',e,'OFFER' if proposal else 'NO_OFFER',
                  'BASIS' if basis else 'NO_BASIS',json.dumps(information),flush=True)
        found=[(t,o) for t,o in offers if o is not None]
        assert len(found)==1 and found[0][0]==EXPECTED, (
            'C11_AKE_HISTORICAL_FIRST_DIVERGENCE', 'expected one original unseeded offer',EXPECTED,
            'actual offers',[(t,o.symbol) for t,o in found])
        assert (found[0][1].symbol,found[0][1].episode_start)==(SYMBOL,CROSS)
        print('C11_HOSTED_AKE_ORIGINAL_UNSEEDED_OFFER',EXPECTED,flush=True)
    finally:
        lane.close()
        oi.db.close()
        store.db.close()


if __name__=='__main__':
    discovery()
    discovery(recover=True)
    discovery(recover=True, contiguous_quarters=3)
    discovery(recover=True, contiguous_quarters=40)
