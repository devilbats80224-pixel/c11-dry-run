"""Causal in-position historical research; neither trade engine nor execution."""
from collections import Counter,defaultdict
from pathlib import Path
import hashlib,json,gzip,os,argparse,math
import numpy as np
from causal_trade_features import SourceReader,aligned_slice,market_features,causal_oi_quality,MIN
from baseline_labels import sha

FIVE=5*MIN
LIFECYCLE="7142155d2d32b235c5eaa5fdae83756439b3f222bc75a3c41200edc95fdd049c"
INVENTORY="c2f93ca0e6be2a82a17e94cec1f5d148ccf3ec0014dd0d2f8ad5e64ce70b6f28"
NOV_START=1793462400000
# Lifecycle source November ends Nov 16 inclusive local date, market proxy may
# extend beyond terminal only inside same declared source split.
SPLITS={"OCT":("train",1790784000000,NOV_START),"NOV":("validation",NOV_START,1794844800000)}

def full_bar_first_close(entry_ms):
    return ((entry_ms+MIN-1)//MIN)*MIN+MIN

def decision_clocks(entry_ms,exit_ms):
    first=((full_bar_first_close(entry_ms)+FIVE-1)//FIVE)*FIVE
    return range(first,exit_ms-MIN,FIVE)

def feature_state(data,oi,price,entry_ms,cutoff,decision):
    if decision!=cutoff+MIN or cutoff%FIVE or price<=0:return None
    clock,px,*_=data
    sl=aligned_slice(clock,full_bar_first_close(entry_ms),cutoff)
    if sl is None:return None
    x=np.asarray(px[sl],float)
    if not np.isfinite(x).all() or (x<=0).any():return None
    # Price and native ATR/ER/quote only through closed cutoff C.
    # OI uses modeled archive T+10-minute visibility at decision D=C+1m.
    f=market_features(data,None,cutoff)
    if f is None:return None
    T=(decision-10*MIN)//FIVE*FIVE
    for name,n in [('5m',1),('15m',3),('1h',12),('24h',288)]:
        q=causal_oi_quality(*oi[0],decision-FIVE,n) if oi and oi[0] is not None else {'endpoint_change_pct':None,'interior_zero_count':None}
        f['oi_change_'+name+'_pct']=q['endpoint_change_pct'] if q['interior_zero_count']==0 else None
        f['oi_endpoint_change_'+name+'_pct']=q['endpoint_change_pct']
        f['oi_interior_zero_count_'+name]=q['interior_zero_count']
    mark=float(x[-1,3]);peak=max(price,float(np.max(x[:,1])));trough=min(price,float(np.min(x[:,2])))
    # R basis is fixed 6% price risk + estimated two-side fee; no future
    # stop movement or actual terminal P&L in model features.
    unit_risk=price*(.06+.0005*1.94)
    f.update(age_minutes=(cutoff-entry_ms)/MIN,
        held_close_return_pct=(mark/price-1)*100,
        earned_peak_pct=(peak/price-1)*100,
        adverse_to_cutoff_pct=(1-trough/price)*100,
        giveback_pct_points=(peak-mark)/price*100,
        earned_peak_R=(peak-price)/unit_risk,
        mark_R=(mark-price)/unit_risk,
        giveback_R=(peak-mark)/unit_risk)
    return f,T

def future_path(clock,px,decision,horizon,exit_ms,split_end):
    # Counterfactual hold from next-minute delayed decision open, not actual
    # execution. Label final bar close; censor gap or split-boundary crossing.
    end=decision+horizon*MIN
    if end>=split_end:return None,"split_purge"
    sl=aligned_slice(clock,decision+MIN,end)
    if sl is None:return None,"source_gap"
    x=np.asarray(px[sl],float)
    if not np.isfinite(x).all() or (x<=0).any():return None,"source_invalid"
    op=float(x[0,0]);terminal=float(x[-1,3])
    return dict(label_maturity_E=end,
        favorable_pct=max(0.,float(np.max(x[:,1])/op-1)*100),
        adverse_pct=max(0.,float(1-np.min(x[:,2])/op)*100),
        keep_vs_delayed_exit_gross_pct=(terminal/op-1)*100,
        extends_after_original_exit=end>=exit_ms,
        price_proxy_not_actual_fill=True),"known"

def build(source,labels,inventory,official_existing,output):
    if sha(labels)!=LIFECYCLE or sha(inventory)!=INVENTORY:raise ValueError("input pin")
    obj=json.loads(labels.read_text()); reader=SourceReader(source,inventory,INVENTORY,official_existing)
    stats={m:Counter() for m in SPLITS}; seen=set()
    # Deterministic compact one copy, JSON records in gzip, no raw market series.
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as stream, gzip.GzipFile(fileobj=stream,mode="wb",mtime=0,filename="") as gz:
        for month,(split,split_start,split_end) in SPLITS.items():
            s=stats[month];groups=defaultdict(list)
            for r in obj['windows'][month+'_IDEAL']['outcome_labels_not_features']:
                key=month,r['symbol'],r['entry_E']
                if key in seen:raise ValueError("duplicate campaign")
                seen.add(key);groups[r['symbol']].append(r)
            for sym,trades in sorted(groups.items()):
                try:d=reader.symbol(month,sym);oi=reader.oi(month,sym)
                except (ValueError,KeyError,FileNotFoundError) as e:
                    d=None;oi=None;s['source_held:'+type(e).__name__]+=len(trades)
                for t in trades:
                    s['campaigns']+=1
                    entry=t['entry_execution_clock'];exit_=t['exit_execution_clock'];price=float(t['entry_price'])
                    states=0
                    for C in decision_clocks(entry,exit_):
                        D=C+MIN
                        s['candidate_clocks']+=1
                        if not split_start<=C<D<split_end: s['state_split_purge']+=1;continue
                        res=feature_state(d,oi,price,entry,C,D) if d else None
                        if res is None:s['state_source_held']+=1;continue
                        f,T=res;states+=1;s['state_ready']+=1
                        missing=sum(v is None for k,v in f.items() if k.startswith("oi_"))
                        s['state_oi_all_known' if missing==0 else 'state_oi_missing']+=1
                        fut={}
                        for h in (15,60):
                            lab,reason=future_path(d[0],d[1],D,h,exit_,split_end)
                            fut[str(h)]=lab
                            s[f'label_{h}_{reason}']+=1
                            if lab:s[f'label_{h}_extends_original_exit']+=int(lab['extends_after_original_exit'])
                        row=dict(month=month,split=split,symbol=sym,campaign_entry_E=t['entry_E'],decision_E=D,
                                 price_cutoff_E=C,price_visibility="modeled-close",oi_archive_T=T,
                                 oi_visibility="modeled-T-plus-10m",features=f,
                                 future_price_proxy_outcomes=fut)
                        gz.write((json.dumps(row,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode())
                    s['campaigns_with_states' if states else 'campaigns_without_states']+=1
                del d,oi
    if len(seen)!=269:raise ValueError("campaign coverage")
    return dict(schema="C11_CAUSAL_POSITION_PANEL_V1",scope="OCT train NOV validation; known held campaign sample only, historical selection bias; no Dec tuning; proxy outcomes not actual fills; 6% reference risk not native current stop; observed close and OI visibility modeled not live receipt",input_pins=dict(lifecycle=LIFECYCLE,inventory=INVENTORY),source_pins=reader.pins_used,
                panel_sha=sha(output),panel_bytes=output.stat().st_size,summary={k:dict(v) for k,v in stats.items()},splits=SPLITS)
def main():
    p=argparse.ArgumentParser()
    for n in ('source','labels','inventory','official-existing','output','receipt'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();data=build(a.source,a.labels,a.inventory,a.official_existing,a.output)
    fd=os.open(a.receipt,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:json.dump(data,f,sort_keys=True,separators=(',',':'));f.write('\n')
    print(json.dumps(data['summary']),sha(a.receipt))
if __name__=='__main__':main()
