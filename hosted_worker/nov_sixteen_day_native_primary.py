"""Opt-in packaged NW15 evaluation over the exact NOV16 modeled input stream."""
from collections import Counter, defaultdict
from decimal import Decimal
from importlib.metadata import version
from inspect import getfile
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE, QUARTER, SegmentStart
from closed_minute_basis import project_closed_minutes
from nov_sixteen_day_source_reader import stream

AUTHORITY='MODELED_ANALYTICAL_QUOTE_AWARE_OFFICIAL_1M_DERIVED_WIDE'
ROSTER='ORIGINAL_FROZEN_MODELED_PLAN_NOT_OBSERVED_PUBLISHER'


def need(ok, code):
    if not ok: raise ValueError('C11_NOV16_PRIMARY_'+code)


class DerivedMarket:
    """Same durable analytical segment across shards, never a venue listing proof."""
    def __init__(self, store, symbol, first):
        self.store,self.symbol=store,symbol
        self.pair=symbol[:-4]+'/USDT:USDT'
        self.origin=AUTHORITY
        self.start=((first+QUARTER-1)//QUARTER)*QUARTER
        self.latest=first
        self.cursors={w:self.start for w in (FIVE,QUARTER)}
        self.point={}
        self.estimate_reason=None
        self.rpd_cursor=self.start
        self.begun=False

    def project(self,end):
        for width in (FIVE,QUARTER):
            target=end//width*width
            while self.cursors[width]<target:
                left=self.cursors[width]
                right=min(target,left+260*QUARTER)
                rows=project_closed_minutes(self.store,self.symbol,width,left,right,end)
                if not rows:
                    self.estimate_reason='MODEL_SOURCE_DERIVED_WIDE_CONTINUITY_GAP'
                    return None
                self.store.record(self.symbol,width,rows)
                self.cursors[width]=right
        if end<=self.start:
            self.estimate_reason='MODEL_SOURCE_ANALYTICAL_SEGMENT_NOT_READY'
            return None
        if not self.begun:
            self.store.set_segment(SegmentStart(self.symbol,self.start,self.start+FIVE))
            self.begun=True
        # A bounded native scan per transaction; new symbols can bring a
        # multi-day cold prefix and normally need three successive scans once.
        progress=None
        budget=499
        rounds=max(1,(end-self.rpd_cursor)//(budget*FIVE)+2)
        for _ in range(rounds):
            progress=self.store.rpd_progress(self.symbol,end,end,budget=budget)
            if progress is None or progress.next_open==end:
                break
            if progress.next_open<=self.rpd_cursor:
                break
            self.rpd_cursor=progress.next_open
        if progress is None or progress.next_open!=end:
            self.estimate_reason='MODEL_SOURCE_RPD_NOT_AT_TERMINAL'
            return None
        self.rpd_cursor=end
        self.estimate_reason=None
        return progress.closed()


class NativeConsumer:
    def __init__(self, store, strategy, primary, no_event, sink):
        self.store,self.strategy,self.primary,self.no_event,self.sink=store,strategy,primary,no_event,sink
        self.markets={};self.pending=defaultdict(list);self.count=Counter();self.last_close=None

    def minute(self,s,bar,*,preroll):
        row=ClosedBar(*bar[:2],*map(float,bar[2:]))
        need(row.valid(MINUTE),'BAD_ONE_MINUTE')
        need(preroll or self.last_close is None or row.received_ms>self.last_close,'BACKDATED_MARKET_TICK')
        if s not in self.markets:
            self.markets[s]=DerivedMarket(self.store,s,row.open_ms)
        else:
            rt=self.markets[s]
            need(rt.latest+MINUTE==row.open_ms,'PER_SYMBOL_GAP')
            rt.latest=row.open_ms
        self.pending[s].append(row)

    def close(self,end,roster):
        need(self.last_close is None or self.last_close+FIVE==end,'CLOSE_CLOCK_GAP')
        states={}
        for s,rows in self.pending.items():
            need(rows[-1].received_ms<=end,'FUTURE_BAR')
            self.store.record(s,MINUTE,tuple(rows))
            if rows[-1].received_ms==end:
                states[s]=self.markets[s].project(end)
        self.pending.clear()
        for s,(t,value,a,anchor) in sorted(roster.items()):
            self.count['modeled_keys']+=1
            rt=self.markets.get(s)
            if rt is None:
                rt=SimpleNamespace(symbol=s,origin=AUTHORITY)
            if end%QUARTER:
                row=self.no_event(rt,end,'c11_primary','NW15_NOT_ON_15M_CLOSE','NOT_DUE')
            elif states.get(s) is None:
                self.count['due']+=1
                why=getattr(rt,'estimate_reason',None) or 'MODEL_SOURCE_NO_EXACT_RPD_AT_CLOSE'
                row=self.no_event(rt,end,'c11_primary',why)
            else:
                self.count['due']+=1
                # Install only the original endpoint values for this callback,
                # never assembled historic ranking or other-source normalization.
                rt.point={t:Decimal(value),a:Decimal(anchor)}
                try:
                    row=self.primary(self.strategy,rt,end,states[s])
                finally:
                    rt.point={}
            self.count['actual_callbacks']+=row['actual_callbacks']
            self.count[row['terminal']]+=1
            self.sink(dict(row,roster_authority=ROSTER,wide_basis_equivalence='NOT_ESTABLISHED'))
        self.last_close=end


def run(source, output, *, partition_index=0, partition_count=1, partition_symbols=None):
    from october_contiguous_primary import primary, no_event
    from C11NativePaperCandidate import C11NativePaperCandidate
    need(version('freqtrade')=='2026.10' and Path(getfile(C11NativePaperCandidate))==
         Path('/opt/c11_worker/strategy/C11NativePaperCandidate.py'),'NOT_INSTALLED_PACKAGE')
    with TemporaryDirectory(prefix='nov16-native-analysis-') as tmp, output.open('x') as out:
        db=CausalBars(str(Path(tmp)/'causal.sqlite'))
        strategy=object.__new__(C11NativePaperCandidate)
        strategy.config={'dry_run':True}
        def emit(row):
            out.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+'\n')
        try:
            evaluator=NativeConsumer(db,strategy,primary,no_event,emit)
            def progress(day,clocks,keys,minutes):
                out.flush()
                print('C11_NOV16_PRIMARY_PROGRESS',json.dumps(dict(day=day,clocks=clocks,
                      keys=keys,minutes=minutes,actual_callbacks=evaluator.count['actual_callbacks'],
                      partition_index=partition_index,partition_count=partition_count),sort_keys=True),flush=True)
            evaluator.source_progress=progress
            coverage=stream(source,evaluator,partition_index=partition_index,partition_count=partition_count,
                            partition_symbols=partition_symbols)
            need(evaluator.count['modeled_keys']==coverage['modeled_keys'] and
                 evaluator.count['due']==coverage['nw15_due'] and coverage['clocks']==4608 and
                 (partition_count>1 or (coverage['modeled_keys'],coverage['nw15_due'])==(45860,15305)),
                 'COVERAGE')
            print('C11_NOV16_PACKAGED_PRIMARY',json.dumps(dict(
                coverage=coverage,counts=dict(evaluator.count),basis=AUTHORITY,
                historical_rank_receipts=0,orders=0,canonical_wide_bar_equivalence='NOT_ESTABLISHED'),
                sort_keys=True),flush=True)
        finally:
            db.db.close()


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--partition-index',type=int,default=0)
    p.add_argument('--partition-count',type=int,default=1)
    a=p.parse_args()
    run(a.source,a.output,partition_index=a.partition_index,partition_count=a.partition_count)
