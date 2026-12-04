"""Independent analytical offers, never an authenticated publisher route.

Inputs are modeled original membership and exact pre-shift OI endpoints plus
independently pinned, causal official 1m. Candle wide inputs are derived, not
asserted equal to original direct archive bars. No account or expected fills.
"""
import argparse
from collections import Counter
from dataclasses import asdict
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from archived_routes import SweepBasis, sweep_offer
from causal_bars import CausalBars, FIVE, MINUTE, QUARTER
from live_signal_evidence import alternate_events, array_clock, nw_flags, prices, read_seeded
from nov_sixteen_day_native_primary import NativeConsumer
from nov_sixteen_day_source_reader import stream
from nov_no_shift_oi_selector import DayOiSelector, MANIFEST_PIN
from nw5_entry import first_offer
from sweep_pulses import pulses

AUTH='MODELED_ORIGINAL_ROSTER_NO_OPENMARKET_RECEIPT'
WIDE='OFFICIAL_QUOTE_AWARE_1M_DERIVED_ORIGINAL_WIDE_NOT_ESTABLISHED'


def model_sweep(db,s,origin,end,start,tape,fives):
    # Reuse native pure computations; the production method's live rank and
    # retained listing proof are not emulated. This is never a native offer.
    import numpy as np
    last=end//QUARTER*QUARTER
    quarter=read_seeded(db,s,origin,QUARTER,last,end)
    one=db.range(s,MINUTE,start-10*MINUTE,end,end)
    if not quarter or not one:return None,'MISSING_ANALYTICAL_QUARTER_OR_MINUTE'
    eligible=tuple(range(start,end+FIVE,FIVE))
    alternative=alternate_events(quarter,tuple(e for e in eligible if not e%QUARTER))
    if alternative is None:return None,'ALTERNATE_PATH_PROOF_INCOMPLETE'
    if alternative:return None,'ORIGINAL_ALTERNATE_EVENT'
    t5,k5,r5=nw_flags(fives,FIVE)
    t15,k15,l15=nw_flags(quarter,QUARTER)
    if (not ((t5>=start)&(t5<=end)).any() or not k5[(t5>=start)&(t5<=end)].all()
            or not k15[(t15>=start)&(t15<=end)].all()):
        return None,'ORIGINAL_NW_WINDOW_INCOMPLETE'
    if any(t in r5 or t in l15 for t in eligible):return None,'ORIGINAL_NW_EVENT'
    w=dict(eligible=eligible,origin=dict.fromkeys(eligible,start),r5=r5,l15=l15,t5=t5,t15=t15,
           k5=k5,k15=k15,t=array_clock(one,MINUTE),p=np.asarray(prices(one)))
    found=pulses(w,t15,np.asarray(prices(quarter)),finish=end)
    if len(found)!=1 or found[0][0]!=end:return None,'NO_CURRENT_ANALYTICAL_SWEEP_PULSE'
    points={}
    for e in (start,found[0][2],end):
        ratio=tape.ratio(e)
        if ratio is None or ratio<Decimal('.20'):return None,'SWEEP_EXACT_OI_MISSING'
        points[e]=ratio*100
    window=tuple((r.open_ms+MINUTE,r.high,r.low,r.close) for r in one[-10:])
    q=db.range(s,FIVE,last-6*FIVE,last,end)
    if not q:return None,'SWEEP_EXACT_QUOTE_INPUT_MISSING'
    quote=dict(previous=float(sum(r.quote for r in q[:3])),current=float(sum(r.quote for r in q[3:])),
               previous_end=last-QUARTER,current_end=last)
    bound=SweepBasis(s,start,end,end+1000,w,tuple(map(int,t15)),prices(quarter),(),end,
                     'ABSENT_VERIFIED',points,fives[-1].close,window,quote)
    result=sweep_offer(bound)
    return result, 'ANALYTICAL_SWEEP_OFFER' if result is not None else 'PURE_SWEEP_DECLINED_UNCLASSIFIED'


class Analytical:
    def __init__(self,db,oi,sink):
        self.db=db; self.oi=oi; self.sink=sink;self.count=Counter()
        self.state=NativeConsumer(db,None,None,None,None)
    def minute(self,*a,**kw):self.state.minute(*a,**kw)
    def close(self,e,roster):
        # Day selection changes only source points; CausalBars / RPD / pending
        # minutes and analytical symbol states remain on the same consumer.
        self.oi.advance(e)
        self.state.close(e,{})
        for s,points in sorted(roster.items()):
            tape,start,reason,missing_at=self.oi.tape(s,e,points)
            rt=self.state.markets.get(s)
            rec=dict(symbol=s,bar_E=e,modeled_membership=True,source_basis=AUTH,
                     wide_basis=WIDE,historical_rank_receipt=False,actual_production_offer=False)
            if reason is None:
                f=read_seeded(self.db,s,rt.start,FIVE,e,e) if rt is not None else None
                if f and rt.rpd_cursor==e:
                    offer=first_offer(self.db,tape,s,start,e,e+1000,f)
                    outcome=('ANALYTICAL_NW5_KEEP' if offer.keep else 'ANALYTICAL_NW5_VETO') if offer else 'NO_OFFER_UNCLASSIFIED'
                    self.out(dict(rec,route='c11_nw5',episode_start=start,outcome=outcome,
                                  modeled_offer=asdict(offer) if offer else None))
                    sw,why=model_sweep(self.db,s,rt.start,e,start,tape,f)
                    self.out(dict(rec,route='c11_supplement',episode_start=start,outcome=why,
                                  modeled_offer=asdict(sw) if sw else None))
                    continue
                reason='ANALYTICAL_5M_OR_RPD_HISTORY_NOT_READY'
            for route in ('c11_nw5','c11_supplement'):
                self.out(dict(rec,route=route,outcome='UNAVAILABLE',reason=reason,
                              first_unproved_oi_close=missing_at))
    def source_progress(self,day,clocks,keys,minutes):
        print('C11_NOV_MODELED_ROUTE_PROGRESS',json.dumps(dict(
             day=day,clocks=clocks,modeled_keys=keys,minutes=minutes,
             completed_route_rows=sum(self.count.values())),sort_keys=True),flush=True)
    def out(self,r):
        self.count[(r['route'],r['outcome'])]+=1
        self.sink(r)


def run(source,oi,pin,output,partition_index,partition_count,*,partition_symbols=None):
    tape=DayOiSelector(oi,pin)
    from inspect import getfile
    if any(not Path(getfile(fn)).is_relative_to('/opt/c11_worker') for fn in (first_offer,sweep_offer)):
        raise ValueError('C11_NOV_MODELED_ROUTE_NOT_PACKAGED')
    with TemporaryDirectory(prefix='nov-nw5-sweep-causal-') as tmp, output.open('x') as out:
        db=CausalBars(str(Path(tmp)/'route.sqlite'))
        try:
            evaluator=Analytical(db,tape,lambda r:out.write(json.dumps(r,sort_keys=True,ensure_ascii=False)+'\n'))
            v=stream(source,evaluator,partition_index=partition_index,partition_count=partition_count,
                     partition_symbols=partition_symbols)
            if tape.loaded_days!=16 or sum(evaluator.count.values())!=2*v['modeled_keys']:
                raise ValueError('C11_NOV_MODELED_ROUTE_COVERAGE')
            print(json.dumps(dict(coverage=v,outcomes=[(*k,n) for k,n in sorted(evaluator.count.items())],
                authority=AUTH,historical_rank_receipts=0,orders=0),sort_keys=True))
        finally:db.db.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for x in ('source','oi','output'):p.add_argument(x,type=Path)
    p.add_argument('--oi-sha',default=MANIFEST_PIN)
    p.add_argument('--partition-index',type=int,default=0)
    p.add_argument('--partition-count',type=int,default=1)
    a=p.parse_args()
    run(a.source,a.oi,a.oi_sha,a.output,a.partition_index,a.partition_count)
