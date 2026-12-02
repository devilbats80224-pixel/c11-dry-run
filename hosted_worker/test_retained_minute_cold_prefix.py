"""Automatic cold start from the owner's verified 1m continuity, not a seed."""
from pathlib import Path
from types import SimpleNamespace as N

from atr_er_checkpoint import AtrErCheckpoint
from auto_cold_archive import AutoColdAdmission
from causal_bars import CausalBars,ClosedBar,FIVE,MINUTE,QUARTER
from native_minute_admission_loop import MinuteAdmissionLoop

END=1795773600000
ORIGIN=END-32*QUARTER
CUTOFF=END-QUARTER
WALL=END+100
SYMBOL='之前沒看過USDT'
FACT=N(symbol=SYMBOL,pair='之前沒看過/USDT:USDT',origin=ORIGIN,boundary=END)


def main():
    store=CausalBars(':memory:')
    AtrErCheckpoint(store)
    gap=ORIGIN+MINUTE
    def bar(t):
        return ClosedBar(t,t+MINUTE,100,101,99,100,10,1000)
    store.record(SYMBOL,MINUTE,tuple(bar(t) for t in range(ORIGIN,CUTOFF,MINUTE) if t!=gap))
    live=[True]
    owner=N(store=store,check_store=lambda:None,tap=N(current=lambda f:live[0] and f is FACT),
            cold_delivery_window=lambda:True,cold_delivery_allows=lambda f:live[0] and f is FACT)
    def unexpected(*_):
        raise AssertionError('C11_RETAINED_LOCAL_PATH_OPENED_NETWORK')
    lane=AutoColdAdmission(lambda:WALL,unexpected)
    try:
        offer=getattr(lane,'offer_retained',None)
        assert callable(offer),'C11_NO_AUTO_RETAINED_MINUTE_COLD_PREFIX'
        assert offer(owner,FACT) is None  # one missing original 1m must not guess
        assert store.segment(SYMBOL) is None
        store.record(SYMBOL,MINUTE,(bar(gap),))
        owner.cold_prefix=lane
        minute_owner=MinuteAdmissionLoop(owner,unexpected)
        minute_owner.enroll_cold((FACT,))
        assert lane.pending[SYMBOL].status=='AUTO_RETAINED_MINUTES_QUEUED'
        minute_owner.close()
        lane.tick(owner,prepare_only=True)
        assert lane.active is not None
        source,prefix=lane.active[2].result(timeout=5)
        assert not Path(source.directory).exists()
        assert (prefix.rpd.origin,prefix.rpd.next_open)==(ORIGIN,CUTOFF)
        assert {w for w,_ in prefix.atr}=={FIVE,QUARTER}
        live[0]=False
        lane.tick(owner,ready_only=True)
        assert store.segment(SYMBOL) is None
        live[0]=True
        lane.tick(owner,ready_only=True)
        assert store.segment(SYMBOL).open_ms==ORIGIN
        assert store.db.execute('SELECT cutoff FROM cold_prefix_lineage WHERE symbol=?',(SYMBOL,)).fetchone()==(CUTOFF,)
        assert store.db.execute('SELECT count(*) FROM rpd_checkpoint').fetchone()==(1,)
        assert store.db.execute('SELECT count(*) FROM atr_er_checkpoint').fetchone()==(2,)
    finally:
        lane.close()
        store.db.close()
    print('C11_RETAINED_UNFAMILIAR_COLD_PREFIX_PASS')


def older_but_fully_retained_can_queue_without_archive():
    old_origin=END-300*QUARTER  # older than the prior 260-quarter listing gate
    fact=N(symbol=SYMBOL,pair=FACT.pair,origin=old_origin,boundary=END)
    store=CausalBars(':memory:')
    AtrErCheckpoint(store)
    owner=N(store=store,check_store=lambda:None,tap=N(current=lambda x:x is fact),
            cold_delivery_window=lambda:True,cold_delivery_allows=lambda x:x is fact)
    def unexpected_archive(*_):
        raise AssertionError('C11_OLDER_RETAINED_HISTORY_UNEXPECTED_NETWORK_REQUEST')
    lane=AutoColdAdmission(lambda:WALL,unexpected_archive)
    gap=old_origin+260*QUARTER  # an actual missing minute at the page join
    def bar(t):
        return ClosedBar(t,t+MINUTE,100,101,99,100,10,1000)
    try:
        store.record(SYMBOL,MINUTE,tuple(bar(t) for t in range(old_origin,CUTOFF,MINUTE) if t!=gap))
        assert lane.offer_retained(owner,fact) is None, 'C11_OLDER_COLD_PREFIX_INVENTED_A_MISSING_MINUTE'
        store.record(SYMBOL,MINUTE,(bar(gap),))
        assert lane.offer_retained(owner,fact)=='AUTO_RETAINED_MINUTES_QUEUED',(
            'C11_OLDER_FULLY_RETAINED_COLD_PREFIX_WRONGLY_REJECTED')
        assert len(lane.pending[SYMBOL].retained[1])==(CUTOFF-old_origin)//MINUTE
        assert store.segment(SYMBOL) is None  # only queue, no premature authorization
        lane.tick(owner,prepare_only=True)
        source,prefix=lane.active[2].result(timeout=25)
        assert (source.origin,prefix.rpd.origin,prefix.rpd.next_open)==(old_origin,old_origin,CUTOFF)
        assert tuple(b.open_ms for b in prefix.quarters)==tuple(range(CUTOFF-260*QUARTER,CUTOFF,QUARTER))
        assert {width for width,_ in prefix.atr}=={FIVE,QUARTER}
        lane.tick(owner,ready_only=True)
        assert store.segment(SYMBOL).open_ms==old_origin
        assert store.db.execute('SELECT COUNT(*) FROM rpd_checkpoint WHERE symbol=?',(SYMBOL,)).fetchone()==(1,)
        assert store.db.execute('SELECT COUNT(*) FROM atr_er_checkpoint WHERE symbol=?',(SYMBOL,)).fetchone()==(2,)
        print('C11_OLDER_RETAINED_FULL_NATIVE_CHECKPOINT_WITHOUT_REDOWNLOAD')
    finally:
        lane.close()
        store.db.close()


def old_listing_with_blank_state_uses_recent_required_rows():
    # Published market identity is old, but there is no checkpoint to resume.
    # Supply only actual usable recent 1m rows, not a fake market start or 2020 replay.
    listing=1_577_836_800_000  # 2020-01-01 UTC, exact quarter boundary
    fact=N(symbol=SYMBOL,pair=FACT.pair,origin=listing,boundary=END)
    store=CausalBars(':memory:')
    AtrErCheckpoint(store)
    owner=N(store=store,check_store=lambda:None,tap=N(current=lambda x:x is fact),
            cold_delivery_window=lambda:True,cold_delivery_allows=lambda x:x is fact)
    def unexpected_archive(*_):
        raise AssertionError('C11_BLANK_OLD_CONTRACT_TRIED_ARCHIVE_FROM_LISTING')
    lane=AutoColdAdmission(lambda:WALL,unexpected_archive)
    # 401 previous quarter bars are enough for original ATR/ER data, with
    # 260 quarters for NW15 and 260 fives for RPD. The final quarter is
    # independently received by the native terminal lane.
    earliest=CUTOFF-401*QUARTER
    try:
        store.record(SYMBOL,MINUTE,tuple(ClosedBar(t,t+MINUTE,100,101,99,100,10,1000)
                     for t in range(earliest,CUTOFF,MINUTE)))
        assert store.segment(SYMBOL) is None
        actual=lane.offer_retained(owner,fact)
        assert actual=='AUTO_RETAINED_MINUTES_QUEUED',(
            'C11_BLANK_OLD_CONTRACT_IGNORED_COMPLETE_RECENT_CANONICAL_HISTORY',actual)
        assert fact.origin==listing and store.segment(SYMBOL) is None
        lane.tick(owner,prepare_only=True)
        source,prefix=lane.active[2].result(timeout=25)
        assert (source.origin,source.retained_listing_ms,prefix.rpd.next_open)==(earliest,listing,CUTOFF)
        assert prefix.rpd.origin==earliest
        assert tuple(row.open_ms for row in prefix.quarters)==tuple(range(CUTOFF-260*QUARTER,CUTOFF,QUARTER))
        lane.tick(owner,ready_only=True)
        proof=store.contract_segment(SYMBOL,listing,WALL)
        assert proof is not None and proof.open_ms==earliest
        assert store.contract_segment(SYMBOL,listing+QUARTER,WALL) is None
        assert store.contract_segment(SYMBOL,listing,WALL-1) is None
        # The sealed build test has no writable filesystem. Round-trip the
        # database image through SQLite to a separately opened connection.
        image=store.db.serialize()
        reopened=CausalBars(':memory:')
        try:
            reopened.db.deserialize(image)
            assert reopened.contract_segment(SYMBOL,listing,WALL)==proof
            assert reopened.db.execute(
                'SELECT count(*) FROM atr_er_checkpoint WHERE symbol=?',(SYMBOL,)).fetchone()==(2,)
            from live_signal_evidence import read_seeded
            assert reopened.range(SYMBOL,FIVE,earliest,CUTOFF,WALL)==()
            actual=read_seeded(reopened,SYMBOL,proof.open_ms,FIVE,CUTOFF,WALL)
            expected=(CUTOFF-earliest)//FIVE
            assert len(actual)==expected, (
                f'C11_RETAINED_ROUTE_FIVE_BASIS_NOT_READABLE expected={expected} actual={len(actual)}')
            assert (actual[0].open_ms,actual[-1].open_ms+FIVE)==(earliest,CUTOFF)
            assert all(row.received_ms==row.open_ms+FIVE and row.close==100 for row in actual)
            assert read_seeded(reopened,SYMBOL,proof.open_ms,FIVE,CUTOFF,WALL-1)==()
            assert read_seeded(reopened,SYMBOL,proof.open_ms+FIVE,FIVE,CUTOFF,WALL)==()
            # Force more than one history page past the retained state.
            # A deterministic convergence witness stands in for AKE's
            # separately verified candles; assert no fixed warmup cap.
            import live_signal_evidence as routes
            from unittest.mock import patch
            deep=CUTOFF-1900*QUARTER
            reopened.record(SYMBOL,QUARTER,tuple(
                ClosedBar(t,t+QUARTER,100,101,99,100,10,1000)
                for t in range(deep,CUTOFF,QUARTER)
                if not reopened.range(SYMBOL,QUARTER,t,t+QUARTER,WALL)))
            reader=getattr(routes,'read_sweep_quarter_seed',lambda *_: ((),None))
            tested=[]
            def convergence(rows,_required):
                tested.append(len(rows))
                return () if len(rows)>=1820 else None
            with patch.object(routes,'alternate_events',side_effect=convergence):
                basis,alternate=reader(reopened,SYMBOL,listing,proof,CUTOFF,WALL,(CUTOFF,))
            assert alternate==() and len(basis)>=1820, (
                f'C11_SWEEP_DYNAMIC_PREFIX_UNREADABLE expected=convergence_after_1820 actual={len(basis)} {tested}')
            assert tested and tested[0]<1820 and tested[-1]>=1820
            assert basis[-1].open_ms+QUARTER==CUTOFF
            assert all(b.open_ms-a.open_ms==QUARTER for a,b in zip(basis,basis[1:]))
            assert reader(reopened,SYMBOL,listing+QUARTER,proof,CUTOFF,WALL,(CUTOFF,))==((),None)
            assert reader(reopened,SYMBOL,listing,proof,CUTOFF,WALL-1,(CUTOFF,))==((),None)
            # A local bootstrap is not proof that older source candles exist.
            # Store a real one-quarter hole well outside the NW15 lane and
            # another earlier hole. Ask for only the first unmet interval.
            gap=CUTOFF-800*QUARTER
            older=gap-2*QUARTER
            with reopened.db:
                for t in (gap,older):
                    reopened.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms=?',
                                        (SYMBOL,QUARTER,t))
            plan=getattr(routes,'sweep_quarter_deficit',lambda *_:None)
            with patch.object(routes,'alternate_events',side_effect=convergence):
                expected=(gap,gap+QUARTER)
                actual=plan(reopened,SYMBOL,listing,proof,CUTOFF,WALL,(CUTOFF,))
                assert actual==expected, (
                    f'C11_SWEEP_FIRST_MISSING_PAGE_NOT_PLANNED expected={expected} actual={actual}')
                assert plan(reopened,SYMBOL,listing+QUARTER,proof,CUTOFF,WALL,(CUTOFF,)) is None
                assert plan(reopened,SYMBOL,listing,proof,CUTOFF,WALL-1,(CUTOFF,)) is None
                reopened.record(SYMBOL,QUARTER,(ClosedBar(gap,WALL,100,101,99,100,10,1000),))
                assert plan(reopened,SYMBOL,listing,proof,CUTOFF,WALL,(CUTOFF,))==(older,older+QUARTER)
                reopened.record(SYMBOL,QUARTER,(ClosedBar(older,WALL,100,101,99,100,10,1000),))
                assert plan(reopened,SYMBOL,listing,proof,CUTOFF,WALL,(CUTOFF,)) is None
            # The ordinary NW15 lane must not be widened. The missing
            # minute transport is independently typed and skips stored
            # or in-flight minutes instead of downloading the full quarter.
            import primary_only_route as primary
            choose=getattr(primary,'sweep_missing_minute_ranges',lambda *_:())
            persisted=(gap,gap+2*MINUTE)
            busy=((gap+3*MINUTE,gap+5*MINUTE),)
            wanted=((gap+MINUTE,gap+2*MINUTE),(gap+5*MINUTE,gap+QUARTER))
            exact=tuple(choose(gap,gap+QUARTER,persisted,busy))
            assert exact==wanted, (
                f'C11_SWEEP_EXACT_MINUTE_TRANSPORT_UNAVAILABLE expected={wanted} actual={exact}')
            j=primary.SweepMinuteJob(SYMBOL,11,END,listing,proof.open_ms,gap,*exact[0],'1'*32)
            assert j.valid(WALL) and not j.valid(END-1) and not j.valid(END+QUARTER)
            from dataclasses import replace
            assert not replace(j,start=gap-MINUTE).valid(WALL)
            assert not replace(j,stop=gap+QUARTER+MINUTE).valid(WALL)
            assert not replace(j,listing=gap+MINUTE).valid(WALL)
            span=replace(j,stop=gap+120*MINUTE,gap_stop=gap+120*MINUTE)
            assert span.valid(WALL) and span.weight==2
            assert not replace(span,gap_stop=gap+119*MINUTE).valid(WALL)
            assert not replace(span,gap_stop=gap+510*MINUTE).valid(WALL)
            assert not replace(span,gap_stop=END).valid(WALL)
            assert j.child()==dict(symbol=SYMBOL,start=gap+MINUTE,stop=gap+2*MINUTE,
                                   count=1,width=MINUTE,bootstrap=True,sweep_subset=True)
            from shared_history_child import decode_page
            assert decode_page(j.child())==dict(symbol=SYMBOL,interval='1m',
                                                startTime=j.start,endTime=j.stop-1,limit=1)
            from shared_native_budget import SharedNativeBudget
            assert SharedNativeBudget._data_only_history(j)
            ordinary=primary.PrimaryMinuteJob(SYMBOL,11,END,END+MINUTE,
                                              gap,gap+QUARTER,'2'*32)
            assert not ordinary.valid(WALL)
            # Exercise stock owner dispatch and atomic completion on the
            # same native SQLite image. The wire reply and original indicator
            # result are fixtures; the two native stores are real.
            from native_primary_lane import NativePrimaryLane
            from closed_minute_basis import project_closed_minutes
            with reopened.db:
                reopened.db.execute('DELETE FROM candle WHERE symbol=? AND width=? AND open_ms=?',
                                    (SYMBOL,QUARTER,gap))
            hole=gap+MINUTE
            reopened.record(SYMBOL,MINUTE,tuple(
                ClosedBar(t,t+MINUTE,100,101,99,100,10,1000)
                for t in range(gap,gap+QUARTER,MINUTE) if t!=hole))
            live=[False]
            f=N(symbol=SYMBOL,generation=11,origin=listing,boundary=END)
            wire=[]
            class Wire:
                def __init__(self,auth):self.auth=auth
                def offer(self,job):
                    assert self.auth(job)
                    wire.append(job)
                    self.job=job
                    return True
                def tick(self):
                    r=[hole,'100','101','99','100','10',hole+MINUTE-1,'1000',1,'0','0','0']
                    return self.job,(WALL-1,WALL,[r])
                def close(self):pass
            from observer_store import ObserverStore
            from closed_oi_value import DAY
            import json
            oi=ObserverStore(':memory:')
            points={END-FIVE:'121',END-FIVE-DAY:'100',
                    END-2*FIVE:'110',END-2*FIVE-DAY:'100'}
            blob=json.dumps([dict(symbol=SYMBOL,timestamp=t,sumOpenInterestValue=v)
                             for t,v in points.items()]).encode()
            assert oi.record_usd_oi(SYMBOL,min(points),max(points),WALL-2,WALL-1,blob)
            fake_bot=N(config={'dry_run':True},position_observer=N(store=oi))
            q=N(protection_due=lambda:False,inflight={})
            w=N(store=reopened,run=N(wall=lambda:WALL,closed=False,queue=q),
                worker=N(freqtrade=fake_bot),tap=N(current=lambda fact:fact is f and live[0]),
                minute_admission=N(cycle_headroom=lambda:True))
            owner_lane=NativePrimaryLane(w,Wire)
            try:
                def planner(*args):
                    assert args[1:6]==(SYMBOL,listing,proof,END,WALL)
                    return None if project_closed_minutes(reopened,SYMBOL,QUARTER,gap,gap+QUARTER,WALL) else (gap,gap+QUARTER)
                with patch.object(routes,'sweep_quarter_deficit',side_effect=planner):
                    owner_lane.tick_sweep_history((f,),lambda:True)
                    assert not wire
                    live[0]=True
                    owner_lane.tick_sweep_history((f,),lambda:True)
                    owner_lane.tick_sweep_history((f,),lambda:True)
                    assert [(x.start,x.stop) for x in wire]==[(hole,hole+MINUTE)]
                    assert not project_closed_minutes(reopened,SYMBOL,QUARTER,gap,gap+QUARTER,WALL)
                    owner_lane.pending.drain(owner_lane.complete)
                    assert not project_closed_minutes(reopened,SYMBOL,QUARTER,gap,gap+QUARTER,WALL-1)
                    result=project_closed_minutes(reopened,SYMBOL,QUARTER,gap,gap+QUARTER,WALL)
                    assert result and result[0].received_ms==WALL and result[0].volume==150
                    assert reopened.range(SYMBOL,MINUTE,gap,gap+MINUTE,WALL)[0].received_ms==gap+MINUTE
                    owner_lane.tick_sweep_history((f,),lambda:True)
                    assert len(wire)==1
            finally:
                owner_lane.close()
                oi.db.close()
            print('C11_SWEEP_NATIVE_DATA_ONLY_EXACT_MINUTE_PERSISTED_AND_REPROJECTED')
        finally:
            reopened.db.close()
        print('C11_2020_LISTING_RECENT_LOCAL_RECONSTRUCTION_PASS')
    finally:
        lane.close()
        store.db.close()


def complete_cached_candidates_share_one_ready_owner_pass(*, headroom_loss=False):
    """Regression: ready candidate installation was serialized after worker completion."""
    names=('CACHEDONE','CACHEDTWO','CACHEDTHREE')
    facts=tuple(N(symbol=x+'USDT',pair=x+'/USDT:USDT',origin=ORIGIN,
                  boundary=END,generation=11) for x in names)
    store=CausalBars(':memory:')
    AtrErCheckpoint(store)
    permitted={f.symbol for f in facts}
    ready=lambda f:f.symbol in permitted and any(f is x for x in facts)
    limited=headroom_loss
    def window():
        return not limited or store.segment(facts[0].symbol) is None
    owner=N(store=store,check_store=lambda:None,tap=N(current=ready),
            cold_delivery_window=window,cold_delivery_allows=ready)
    def unexpected_archive(*_):
        raise AssertionError('C11_READY_COLD_CANDIDATE_UNEXPECTED_REFETCH')
    lane=AutoColdAdmission(lambda:WALL,unexpected_archive)
    try:
        for f in facts:
            store.record(f.symbol,MINUTE,tuple(ClosedBar(t,t+MINUTE,100,101,99,100,10,1000)
                         for t in range(ORIGIN,CUTOFF,MINUTE)))
            assert lane.offer_retained(owner,f)=='AUTO_RETAINED_MINUTES_QUEUED'
        lane.tick(owner,prepare_only=True)
        assert set(lane.active_jobs)==permitted
        for _,_,worker in tuple(lane.active_jobs.values()):
            worker.result(timeout=10)
        revoked=facts[1].symbol
        permitted.remove(revoked)
        assert lane.tick(owner,ready_only=True) is True
        if headroom_loss:
            assert store.segment(facts[0].symbol) is not None
            assert store.segment(facts[2].symbol) is None
            assert lane.pending[facts[2].symbol].result is not None
            assert not lane.active_jobs
            limited=False
            assert lane.tick(owner,ready_only=True) is True
        actual={f.symbol for f in facts if store.segment(f.symbol) is not None}
        assert actual==permitted, ('C11_READY_COLD_OWNER_SERIALIZED_INSTALL',
                                   'expected_current',len(permitted),'installed',len(actual))
        assert store.segment(revoked) is None
    finally:
        lane.close()
        store.db.close()
    print('C11_READY_COLD_HEADROOM_RETAINS_PENDING' if headroom_loss
          else 'C11_ALL_CURRENT_READY_COLD_PREFIXES_INSTALL_IN_OWNER_PASS')


if __name__=='__main__':
    main()
    older_but_fully_retained_can_queue_without_archive()
    old_listing_with_blank_state_uses_recent_required_rows()
    complete_cached_candidates_share_one_ready_owner_pass()
    complete_cached_candidates_share_one_ready_owner_pass(headroom_loss=True)
