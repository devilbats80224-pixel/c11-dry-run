"""Owner-only candidate research panel, not an executable strategy or wallet replay.
The candidate decision fields and future proxy labels never enter the feature dict.
No rejected, missing, or unexecuted candidate becomes a realized loss label.
"""
import argparse
import json
from collections import Counter,defaultdict
from pathlib import Path
import numpy as np
from causal_trade_features import SourceReader,aligned_slice,market_features,MIN
from baseline_labels import sha

def future_proxy(clock,px,E,horizon):
    # Predeclared conservative 1m wait after candidate E. Use next minute
    # open after the wait, not the same-close candle or ideal trade receipt.
    start=E+2*MIN;end=start+(horizon-1)*MIN
    sl=aligned_slice(clock,start,end)
    if sl is None:return None
    x=np.asarray(px[sl],float)
    if not np.isfinite(x).all() or (x<=0).any():return None
    entry=float(x[0,0]);close=float(x[-1,3]);gross=close/entry-1
    fee=.0005*(1+close/entry)
    return {'entry_bar_close_E':start,'exit_bar_close_E':end,
            'gross_bps':gross*10000,'net_bps_fee_only':(gross-fee)*10000,
            'net_bps_fee_plus_10bps_each_side':(gross-fee-.001*(1+close/entry))*10000,
            'adverse_pct':max(0.,float(1-np.min(x[:,2])/entry)*100),
            'favorable_pct':max(0.,float(np.max(x[:,1])/entry-1)*100)}

def events(reader,inventory):
    pins=json.loads(inventory.read_text())['candidate_extension']['candidate_source_pins']
    all_events=[]
    for month,count in [('OCT',452),('NOV',178)]:
        p=reader.root/'c11_vectorbt_native_65_closed5_rejected_break_v1'/month/'ALL_5M_ENTRY_SOURCES.json'
        q=reader.root/'c11_preentry_turnover_half_native_20261122_v1'/(month+'_IDEAL_HALF')/'SOURCE_GATE.json'
        a=reader.read(p,pins[str(p)]);b=reader.read(q,pins[str(q)])['rows']
        for src in (p,q):reader.pins_used[str(src.relative_to(reader.root))]=pins[str(src)]
        xs=[(x['symbol'],int(x['E']),'PRIMARY',x['decision']) for x in a if x['decision'] in ('KEEP','VETO')]
        xs += [(x['symbol'],int(x['E']),'SUPPLEMENT',x['state']) for x in b if x['state'] in ('READY','OLD_REJECTED_BREAK_FILTER')]
        if len(xs)!=count or len(set((x[0],x[1]) for x in xs))!=count:raise ValueError('candidate count/identity drift')
        all_events.extend((month,*x) for x in sorted(xs,key=lambda x:(x[1],x[0])))
    return all_events

def run(source,inventory,inventory_sha,official_existing,lifecycle,expected_lifecycle):
    if sha(lifecycle)!=expected_lifecycle:raise ValueError('lifecycle source checksum mismatch')
    obj=json.loads(lifecycle.read_text());labels={}
    for month in ('OCT','NOV'):
        for t in obj['windows'][month+'_IDEAL']['outcome_labels_not_features']:
            key=(month,t['symbol'],t['entry_E'])
            if key in labels:raise ValueError('duplicate actual lifecycle key')
            labels[key]=t['net_u'] if 'net_u' in t else t
    r=SourceReader(source,inventory,inventory_sha,official_existing)
    xs=events(r,inventory);g=defaultdict(list);out=[];status=Counter()
    for month,symbol,E,group,decision in xs:g[month,symbol].append((E,group,decision))
    for (month,symbol),items in g.items():
        try:d=r.symbol(month,symbol);oi=r.oi(month,symbol)
        except (ValueError,KeyError,FileNotFoundError) as e:d=None;oi=None;status['source_hold:'+type(e).__name__]+=1
        for E,group,decision in items:
            cutoff=E-MIN
            f=market_features(d,oi,cutoff) if d else None
            proxy={str(h):future_proxy(d[0],d[1],E,h) if d else None for h in (5,15,60,240)}
            actual=(month,symbol,E) in labels
            status['features_ready' if f else 'features_held']+=1
            status['known_actual_closed' if actual else 'unmatched_actual_not_loss']+=1
            for h,v in proxy.items():status['proxy_'+h+('_ready' if v else '_held')]+=1
            out.append({'month':month,'symbol':symbol,'candidate_E':E,'feature_cutoff_E':cutoff,
                        'causal_features_only':f,'baseline_metadata_not_features':{'group':group,'decision':decision,'actual_closed_matched':actual},
                        'future_proxy_labels_not_features':proxy})
        del d,oi
    return {'schema':'C11_KNOWN_CANDIDATE_PANEL_V1','scope':'frozen known candidate events, not full historical universe; fee and 10bps scenarios are not actual fills; no unexecuted candidate assigned actual P&L','source_pins':r.pins_used,'lifecycle_sha256':expected_lifecycle,'summary':dict(status,candidates=len(xs)),'rows':sorted(out,key=lambda x:(x['candidate_E'],x['symbol']))}

def main():
    p=argparse.ArgumentParser()
    for name in ('source','inventory','official-existing','lifecycle','output'):p.add_argument('--'+name,type=Path,required=True)
    for name in ('inventory-sha','lifecycle-sha'):p.add_argument('--'+name,required=True)
    a=p.parse_args()
    if not a.output.resolve().is_relative_to((Path(__file__).resolve().parents[2]/'receipts').resolve()):raise ValueError('owner output only')
    d=run(a.source,a.inventory,a.inventory_sha,a.official_existing,a.lifecycle,a.lifecycle_sha)
    with a.output.open('x') as f:json.dump(d,f,indent=2,allow_nan=False)
    print(json.dumps(d['summary']))
if __name__=='__main__':main()
