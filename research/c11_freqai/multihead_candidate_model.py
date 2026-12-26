"""Predeclared multi-horizon candidate magnitude/volatility/tail diagnostics.
Never a wallet replay. November was inspected by earlier research: evaluation
only, not an untouched final holdout. A future test needs independent data.
"""
import argparse,json
from pathlib import Path
from datetime import datetime,timezone
import numpy as np
from baseline_labels import sha
from lightgbm import LGBMRegressor,LGBMClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import Ridge,LogisticRegression
from sklearn.metrics import roc_auc_score

HORIZONS=(15,60,240)
TARGETS=('net','downside','tail5','tail10')
PARAMS=dict(n_estimators=40,max_depth=3,num_leaves=7,min_child_samples=20,
            learning_rate=.05,reg_lambda=5.,n_jobs=1,verbosity=-1,
            random_state=17,deterministic=True,force_col_wise=True)

def boundary(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()*1000)

def split(rows,horizon):
    a=boundary('2026-10-25T00:00:00');b=boundary('2026-11-01T00:00:00')
    grouped=([],[],[])
    for r in rows:
        label=r['future_proxy_labels_not_features'].get(str(horizon))
        if not r['causal_features_only'] or not label:continue
        E=r['candidate_E'];end=label['exit_bar_close_E']
        if r['feature_cutoff_E']>=E or end<=E:raise ValueError('noncausal panel')
        if E<a and end<a:grouped[0].append(r)
        elif a<=E<b and end<b:grouped[1].append(r)
        elif E>=b:grouped[2].append(r)
    return grouped

def payload(r,h,target):
    y=r['future_proxy_labels_not_features'][str(h)]
    if target=='net':return y['net_bps_fee_plus_10bps_each_side']
    if target=='downside':return y['adverse_pct']
    if target=='tail5':return int(y['favorable_pct']>=5.)
    if target=='tail10':return int(y['favorable_pct']>=10.)
    raise ValueError('unknown target')

def metrics(y,p,kind):
    y=np.asarray(y,float);p=np.asarray(p,float)
    if kind=='tail':
        p=np.clip(p,0,1)
        d={'brier':float(np.mean((p-y)**2)),'prevalence':float(y.mean()),'predicted_mean':float(p.mean())}
        d['auc']=float(roc_auc_score(y,p)) if len(np.unique(y))==2 else None
    else:
        d={'rmse':float(np.sqrt(np.mean((p-y)**2))),'mae':float(np.mean(np.abs(p-y))),'target_mean':float(y.mean()),'predicted_mean':float(p.mean())}
    return d

def run(panel):
    obj=json.loads(panel.read_text());rows=obj['rows'];out={}
    for h in HORIZONS:
        train,val,test=split(rows,h)
        keys=sorted(train[0]['causal_features_only'])
        # No symbol, E, historical trade status, baseline decision or future price
        # can enter the model; require identical causal feature dictionaries.
        assert all(set(r['causal_features_only'])==set(keys) for r in train+val+test)
        def X(rs):return np.asarray([[float(v) if (v:=r['causal_features_only'][k]) is not None else np.nan for k in keys] for r in rs])
        x=[X(rs) for rs in (train,val,test)]
        targets={}
        for target in TARGETS:
            y=[np.asarray([payload(r,h,target) for r in rs],float) for rs in (train,val,test)]
            tail=target.startswith('tail');kind='tail' if tail else 'regression'
            constant=float(y[0].mean())
            score_key='brier' if tail else 'rmse'
            candidates={'constant':(np.full(len(val),constant),np.full(len(test),constant))}
            if not tail or len(np.unique(y[0]))==2:
                if tail:
                    models={'regularized_linear':make_pipeline(SimpleImputer(strategy='median'),StandardScaler(),LogisticRegression(C=.2,max_iter=500,random_state=17)),
                            'small_tree':LGBMClassifier(**PARAMS)}
                else:
                    models={'regularized_linear':make_pipeline(SimpleImputer(strategy='median'),StandardScaler(),Ridge(alpha=20.)),
                            'small_tree':LGBMRegressor(**PARAMS)}
                for name,model in models.items():
                    model.fit(x[0],y[0])
                    predict=(lambda a:model.predict_proba(a)[:,1]) if tail else model.predict
                    candidates[name]=(predict(x[1]),predict(x[2]))
            v={k:metrics(y[1],p[0],kind) for k,p in candidates.items()}
            selected=min(v,key=lambda k:v[k][score_key]) # validation only
            # Evaluate all frozen diagnostics; do not use this to choose policy.
            t={k:metrics(y[2],p[1],kind) for k,p in candidates.items()}
            targets[target]={'selected_validation':selected,'validation':v,'november_diagnostic':t,
                             'improved_vs_constant_november':t[selected][score_key]<t['constant'][score_key],
                             'admissible_final_holdout':False}
        out[str(h)]={'train':len(train),'validation':len(val),'november_diagnostic':len(test),'features':keys,'targets':targets}
    return {'schema':'C11_MULTIHEAD_PROXY_DIAGNOSTIC_V1','panel_sha256':sha(panel),'scope':'Predeclared fixed split, no Dec16. Proxy labels not actual trades or native wallet. November already inspected. No live sizing approval.','horizons':out}

def main():
    p=argparse.ArgumentParser();p.add_argument('--panel',type=Path,required=True);p.add_argument('--expected-sha',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if sha(a.panel)!=a.expected_sha:raise ValueError('panel hash mismatch')
    if not a.output.resolve().is_relative_to((Path(__file__).resolve().parents[2]/'receipts').resolve()):raise ValueError('owner output only')
    result=run(a.panel)
    with a.output.open('x') as f:json.dump(result,f,indent=2,allow_nan=False)
    for h,v in result['horizons'].items():
        print(h,v['train'],v['validation'],v['november_diagnostic'],[(k,t['selected_validation'],t['improved_vs_constant_november']) for k,t in v['targets'].items()])
if __name__=='__main__':main()
