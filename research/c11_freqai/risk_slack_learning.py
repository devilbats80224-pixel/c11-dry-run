"""Predeclared magnitude-only stop-distance research; no actual order/wallet."""
from pathlib import Path
from collections import defaultdict,Counter
import argparse,json,os,math
import numpy as np
import lightgbm as lgb
from position_learning import load_panel,complete,key,matrix,target,weights,PARAM
from position_panel import LIFECYCLE,INVENTORY
from causal_trade_features import SourceReader,aligned_slice,MIN
from baseline_labels import sha

PIN="d6fe36a60c2ffb2a30d7e8f2d48cee52d0a1eecde72771c4d3b541c27686acd8"
def config():
    p=Path(__file__).with_name("risk_slack_predeclare.json")
    if sha(p)!=PIN:raise ValueError("predeclare changed")
    return json.loads(p.read_text())
def paths(x,stop):
    """One future market path and conservative same-bar stop-before-tail."""
    op=float(x[0,0]);low=peak=op
    for o,h,l,c in x:
        if o<=stop:
            low=min(low,o);return (o/op-1)*100,max(0.,(1-low/op)*100),max(0.,(peak/op-1)*100),True
        if l<=stop:
            peak=max(peak,o);low=min(low,stop)
            return (stop/op-1)*100,max(0.,(1-low/op)*100),max(0.,(peak/op-1)*100),True
        peak=max(peak,h);low=min(low,l)
    return (x[-1,3]/op-1)*100,max(0.,(1-low/op)*100),max(0.,(peak/op-1)*100),False
def proposed_stop(row,mark,entry,distance,activation):
    floor=entry*.94
    if mark<floor:raise ValueError("reference floor already crossed")
    if row['features']['earned_peak_R']<activation or mark<=entry:return floor
    if not math.isfinite(distance) or distance<0:raise ValueError("invalid distance")
    return max(floor,mark*(1-distance/100))
def candidates(cfg):
    out=[dict(id='reference',kind='reference')]
    for a in cfg['activation_earned_R']:
        for m in cfg['atr15_multipliers']:
            out.append(dict(id=f"atr15-{m}-{a}",kind="atr",activation=a,multiplier=m))
        for h in cfg['learned_adverse_heads']:
            for m in cfg['learned_slack_multipliers']:
                out.append(dict(id=f"learned{h}-{m}-{a}",kind="learned",activation=a,multiplier=m,head=h))
    return out
def fit(rows,features):
    X=matrix(rows,features);W=weights(rows)
    return {h:lgb.LGBMRegressor(**PARAM).fit(X,target(rows,h,"adverse_pct"),sample_weight=W) for h in (15,60)}
def paths_for(rows,reader,lifecycle,models,features,cands):
    lookup={(m,r['symbol'],r['entry_E']):r for m in ('OCT','NOV') for r in lifecycle['windows'][m+'_IDEAL']['outcome_labels_not_features']}
    pred={h:m.predict(matrix(rows,features)) for h,m in models.items()}
    by=defaultdict(list)
    for i,r in enumerate(rows):by[r['month'],r['symbol']].append((i,r))
    valid=[];out={c['id']:{15:[],60:[]} for c in cands};held=Counter()
    for (month,symbol),group in sorted(by.items()):
        try:source=reader.symbol(month,symbol)
        except (ValueError,FileNotFoundError,KeyError):source=None
        for i,row in group:
            if source is None:held['source']=held['source']+1;continue
            clock,px,*_=source;D=row['decision_E'];C=row['price_cutoff_E'];entry=float(lookup[key(row)]['entry_price'])
            j=int(np.searchsorted(clock,C))
            if j>=len(clock) or clock[j]!=C:held['close']+=1;continue
            mark=float(px[j,3]);expected=(mark/entry-1)*100
            if not math.isclose(expected,row['features']['held_close_return_pct'],abs_tol=1e-10):raise ValueError("panel close drift")
            if mark<entry*.94:held['reference-floor-crossed']+=1;continue
            slices={h:aligned_slice(clock,D+MIN,D+h*MIN) for h in (15,60)}
            if any(s is None for s in slices.values()):held['future-source']+=1;continue
            xs={h:np.asarray(px[s],float) for h,s in slices.items()}
            if any(not np.isfinite(x).all() or (x<=0).any() for x in xs.values()):held['future-invalid']+=1;continue
            # Verify actual proxy original open/terminal bounds match existing label.
            for h,x in xs.items():
                if not math.isclose((x[-1,3]/x[0,0]-1)*100,row['future_price_proxy_outcomes'][str(h)]['keep_vs_delayed_exit_gross_pct'],abs_tol=1e-10):raise ValueError("future label drift")
            valid.append(row)
            for c in cands:
                if c['kind']=='reference':stop=entry*.94
                else:
                    value=row['features']['pct_atr15'] if c['kind']=='atr' else max(0.,float(pred[c['head']][i]))
                    stop=proposed_stop(row,mark,entry,value*c['multiplier'],c['activation'])
                for h,x in xs.items():out[c['id']][h].append(paths(x,stop))
        del source
    return valid,out,dict(held)
def metrics(rows,out,cfg):
    W=weights(rows);results={}
    ref=out["reference"]
    for name,values in out.items():
        result={}
        for h in (15,60):
            v=np.array(values[h]);r=np.array(ref[h]);tails={}
            for p in cfg['tail_threshold_pct']:
                b=r[:,2]>=p;keep=b&(v[:,2]>=p)
                tails[str(p)]={'baseline_rows':int(b.sum()),'retained_rows':int(keep.sum()),'weighted_retention':float(np.sum(W*keep)/np.sum(W*b)) if b.any() else None}
            result[str(h)]={'mean_proxy_return_pct':float(np.average(v[:,0],weights=W)),
                'mean_adverse_pct':float(np.average(v[:,1],weights=W)),
                'utility':float(np.average(v[:,0]-.25*v[:,1],weights=W)),
                'stop_rows':int(v[:,3].sum()),'tails':tails}
        results[name]=result
    return results
def objective(x):return sum(v['utility'] for v in x.values())/2
def eligible(x,ref,cfg):
    return objective(x)>objective(ref) and all(t['weighted_retention'] is not None and t['weighted_retention']>=cfg['minimum_weighted_tail_retention'] for h in x.values() for t in h['tails'].values())
def run(panel,source,labels,inventory,official):
    cfg=config()
    if sha(labels)!=LIFECYCLE or sha(inventory)!=INVENTORY:raise ValueError("source pin")
    orig=json.loads(labels.read_text());train,val,nov,purge=load_panel(panel)
    tr,va,no=[list(filter(complete,x)) for x in (train,val,nov)]
    features=sorted(tr[0]['features']);models=fit(tr,features)
    reader=SourceReader(source,inventory,INVENTORY,official);cands=candidates(cfg)
    rows,out,held=paths_for(va,reader,orig,models,features,cands)
    m=metrics(rows,out,cfg);ref=m['reference']
    passing=[c for c in cands if c['kind']!='reference' and eligible(m[c['id']],ref,cfg)]
    atr=[c for c in passing if c['kind']=='atr'];learned=[c for c in passing if c['kind']=='learned']
    best_atr=max(atr,key=lambda c:objective(m[c['id']])) if atr else None
    best_learned=max(learned,key=lambda c:objective(m[c['id']])) if learned else None
    # An ML route must beat both reference and a qualifying simple ATR route.
    selected=best_learned if best_learned and (best_atr is None or objective(m[best_learned['id']])>objective(m[best_atr['id']])) else None
    # November separate diagnostic: frozen policy only (if qualified), plus reference and
    # predeclared best qualifying October ATR; never choose on November.
    final_candidates=[cands[0]]+([best_atr] if best_atr else [])+([selected] if selected else [])
    final=fit(tr+va,features) if selected else models
    nrows,nout,nheld=paths_for(no,reader,orig,final,features,final_candidates)
    nm=metrics(nrows,nout,cfg)
    result=dict(schema="C11_RISK_SLACK_EXPLORATORY_V1",predeclare_sha=PIN,scope="counterfactual price path, no actual stop/venue fill, no native policy certification, October selection only; November diagnostic",
                source_pins=reader.pins_used,panel_sha=sha(panel),labels_sha=sha(labels),inventory_sha=sha(inventory),candidates=cands,
                oct_validation_complete=len(va),oct_path_rows=len(rows),oct_path_held=held,oct_metrics=m,passing=[c['id'] for c in passing],best_atr=best_atr,best_learned=best_learned,selected_policy=selected,
                nov_path_rows=len(nrows),nov_path_held=nheld,nov_metrics=nm,nov_selected_pass=None if selected is None else eligible(nm[selected['id']],nm['reference'],cfg))
    return result
def main():
    p=argparse.ArgumentParser()
    for n in ('panel','source','labels','inventory','official-existing','receipt'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();r=run(a.panel,a.source,a.labels,a.inventory,a.official_existing)
    fd=os.open(a.receipt,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:json.dump(r,f,sort_keys=True,separators=(',',':'),allow_nan=False);f.write('\n')
    print(json.dumps({k:r[k] for k in ('oct_path_rows','oct_path_held','passing','best_atr','selected_policy','nov_path_rows','nov_selected_pass')}),sha(a.receipt))
if __name__=='__main__':main()
