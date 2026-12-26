"""Offline exploratory LightGBM exit-policy research, not a FreqAI/live strategy.
Only October fits and selection; November held out. Proxy evaluations are not
additive wallet P&L. Protect means delayed-open exit versus extra fixed hold.
"""
import gzip,hashlib,json,os,argparse,math
from collections import defaultdict
from pathlib import Path
import numpy as np
from scipy.stats import spearmanr
import lightgbm as lgb
from baseline_labels import sha

PANEL_SHA="e0848f262f03ba6daa642ac830bfd35dbd68d7f1e89787a506a5bd02ef3acbf3"
OCT_SPLIT=1792598400000 # Oct 22 00:00 Taipei, predetermined
HORIZONS=(15,60)
TARGETS=("keep_vs_delayed_exit_gross_pct","adverse_pct","favorable_pct")
PARAM=dict(n_estimators=32,num_leaves=7,max_depth=3,min_child_samples=40,learning_rate=.08,n_jobs=1,verbosity=-1,random_state=17)
# Declared finite choices; no optimization on November.
GRID=((.0,0.),(.25,0.),(.5,0.),(.25,.25),(.5,.25),(.5,.5))
PROXY_RISK_PENALTY=.25
MIN_TAIL_RETENTION=.90

def key(r):return r["month"],r["symbol"],r["campaign_entry_E"]
def complete(r):
    return all(type(v) in (float,int) and math.isfinite(v) for v in r['features'].values()) and all(r['future_price_proxy_outcomes'][str(h)] is not None for h in HORIZONS)
def load_panel(path):
    if sha(path)!=PANEL_SHA:raise ValueError("panel pin")
    with gzip.open(path,'rt') as f:rows=[json.loads(x) for x in f]
    if len(rows)!=10190:raise ValueError("panel count")
    groups=defaultdict(list)
    for r in rows:groups[key(r)].append(r)
    early=[];valid=[];nov=[];purged=[]
    for k,g in groups.items():
        if k[0]=="NOV":nov.extend(g);continue
        if k[0]!="OCT":raise ValueError("unexpected month")
        # Entire campaign partition; no labels crossing chronology.
        if k[2]<OCT_SPLIT and all(r['decision_E']<OCT_SPLIT and all(v is not None and v['label_maturity_E']<OCT_SPLIT for v in r['future_price_proxy_outcomes'].values()) for r in g):
            early.extend(g)
        elif k[2]>=OCT_SPLIT and all(r['decision_E']>=OCT_SPLIT for r in g):valid.extend(g)
        else:purged.extend(g)
    return early,valid,nov,purged

def matrix(rows,features):
    return np.array([[r['features'][k] for k in features] for r in rows],float)
def target(rows,h,k):return np.array([r['future_price_proxy_outcomes'][str(h)][k] for r in rows],float)
def weights(rows):
    n=defaultdict(int)
    for r in rows:n[key(r)]+=1
    return np.array([1/n[key(r)] for r in rows],float)
def fit(rows,features):
    x=matrix(rows,features);w=weights(rows);models={};means={}
    for h in HORIZONS:
        for k in TARGETS:
            y=target(rows,h,k);name=f"{h}:{k}"
            models[name]=lgb.LGBMRegressor(**PARAM).fit(x,y,sample_weight=w)
            means[name]=float(np.average(y,weights=w))
    return models,means
def predictions(rows,features,models):
    x=matrix(rows,features)
    return {k:m.predict(x) for k,m in models.items()}
def skill(rows,p,means):
    w=weights(rows);out={}
    for name,v in p.items():
        hs,k=name.split(':');y=target(rows,int(hs),k);rho=spearmanr(y,v).statistic
        out[name]=dict(weighted_MAE=float(np.average(abs(y-v),weights=w)),
                       constant_MAE=float(np.average(abs(y-means[name]),weights=w)),
                       spearman=float(rho) if math.isfinite(rho) else None)
    return out
def score(pred,penalty):
    return np.minimum(pred['15:keep_vs_delayed_exit_gross_pct'],pred['60:keep_vs_delayed_exit_gross_pct'])-penalty*np.maximum(pred['15:adverse_pct'],pred['60:adverse_pct'])
def evaluate(rows,protect):
    w=weights(rows);hold=~protect;res={};f=np.array([r['features']['earned_peak_pct'] for r in rows])
    for h in HORIZONS:
        ret=target(rows,h,TARGETS[0]);adv=target(rows,h,TARGETS[1]);fav=target(rows,h,TARGETS[2])
        base=ret-PROXY_RISK_PENALTY*adv
        kept=hold*ret; risk=hold*adv
        t={}
        for pct in (5,10):
            tail=fav>=pct
            t[str(pct)]=dict(rows=int(tail.sum()),retained_rows=int((tail&hold).sum()),weighted_retention=float(np.sum(w*tail*hold)/np.sum(w*tail)) if tail.any() else None)
        res[str(h)]=dict(weighted_proxy_return_pct=float(np.average(kept,weights=w)),
                         weighted_proxy_adverse_pct=float(np.average(risk,weights=w)),
                         weighted_utility=float(np.average(kept-PROXY_RISK_PENALTY*risk,weights=w)),
                         all_hold_utility=float(np.average(base,weights=w)),
                         weighted_gainmass=float(np.sum(w*np.maximum(kept,0))),
                         weighted_lossmass=float(np.sum(w*np.maximum(-kept,0))),
                         tails=t)
    return dict(hold_rows=int(hold.sum()),protect_rows=int(protect.sum()),weighted_protect_fraction=float(np.average(protect,weights=w)),
                earned_peak5_protect_rows=int(((f>=5)&protect).sum()),horizons=res)
def retention_ok(r):
    # Preserve favorable price-tail opportunities in each horizon; if no
    # opportunities there is no empirical evidence to certify that constraint.
    return all(v['weighted_retention'] is not None and v['weighted_retention']>=MIN_TAIL_RETENTION
               for h in r['horizons'].values() for v in h['tails'].values())
def objective(r):return sum(h['weighted_utility'] for h in r['horizons'].values())/len(HORIZONS)
def select_policy(choices,hold):
    safe=[c for c in choices if c['eligible'] and objective(c['metrics'])>objective(hold)]
    return max(safe,key=lambda c:objective(c['metrics'])) if safe else None
def run(path):
    groups=load_panel(path)
    train,val,nov,purge=groups
    eligible=[list(filter(complete,g)) for g in (train,val,nov)]
    tr,va,no=eligible
    if not tr or not va or not no:raise ValueError("empty split")
    features=sorted(tr[0]['features'])
    if any(set(r['features'])!=set(features) for g in eligible for r in g):raise ValueError("feature schema")
    models,means=fit(tr,features)
    vp=predictions(va,features,models)
    choices=[]
    for penalty,threshold in GRID:
        should=score(vp,penalty)<threshold
        e=evaluate(va,should);choices.append(dict(penalty=penalty,threshold=threshold,eligible=retention_ok(e),metrics=e))
    hold=evaluate(va,np.zeros(len(va),bool))
    fixed=evaluate(va,np.array([r['features']['earned_peak_R']>=1 and r['features']['giveback_R']>=.5 for r in va]))
    selected=select_policy(choices,hold)
    # Freeze Oct-only full refit with no Nov selection. The training/validation
    # within October was grouped, then all complete October campaigns refit.
    final_rows=tr+va
    final,base=fit(final_rows,features)
    npred=predictions(no,features,final)
    nov_selected=evaluate(no,score(npred,selected['penalty'])<selected['threshold']) if selected else None
    result=dict(schema="C11_POSITION_LEARNING_V1",panel_sha=PANEL_SHA,scope="exploratory offline native LightGBM library, not FreqAI loop; proxy hold-vs-protect only, no wallet or profit claim, no Dec tuning",
      features=features,params=PARAM,split_cutoff=OCT_SPLIT,training_group_counts=[len(set(key(r) for r in g)) for g in groups],
      source_rows=[len(g) for g in groups],complete_rows=[len(g) for g in eligible],final_refit_rows=len(final_rows),
      complete_rule="all feature keys finite; missing source original-policy fallback, not counted as veto",
      grid=GRID,selection_objective="campaign-equal weighted mean 15/60 proxy return minus 0.25 adverse; each 5/10 percent favorable tail weighted retention>=90%, only if strict improvement over hold",
      oct_validation_skill=skill(va,vp,means),oct_validation_hold=hold,oct_validation_fixed_protect=fixed,oct_validation_candidates=choices,
      selected_policy=None if selected is None else {k:selected[k] for k in ('penalty','threshold')},
      nov_skill=skill(no,npred,base),nov_hold=evaluate(no,np.zeros(len(no),bool)),
      nov_fixed_protect=evaluate(no,np.array([r['features']['earned_peak_R']>=1 and r['features']['giveback_R']>=.5 for r in no])),
      nov_selected=nov_selected,nov_selected_tail_ok=None if nov_selected is None else retention_ok(nov_selected))
    artifact=dict(schema="C11_POSITION_EXPLORATORY_MODELS_V1",panel_sha=PANEL_SHA,features=features,params=PARAM,
                  policy=result['selected_policy'],models={k:v.booster_.model_to_string() for k,v in final.items()})
    return result,artifact

def main():
    p=argparse.ArgumentParser();p.add_argument('--panel',type=Path,required=True);p.add_argument('--receipt',type=Path,required=True);p.add_argument('--models',type=Path,required=True);a=p.parse_args()
    r,models=run(a.panel)
    fd=os.open(a.models,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f,gzip.GzipFile(fileobj=f,mode='wb',mtime=0,filename='') as gz:
        gz.write(json.dumps(models,sort_keys=True,separators=(',',':'),allow_nan=False).encode())
    r['model_artifact_sha']=sha(a.models)
    fd=os.open(a.receipt,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:json.dump(r,f,sort_keys=True,separators=(',',':'),allow_nan=False);f.write('\n')
    print(json.dumps({k:r[k] for k in ('source_rows','complete_rows','selected_policy','nov_selected_tail_ok')},sort_keys=True),sha(a.receipt),r['model_artifact_sha'])
if __name__=='__main__':main()
