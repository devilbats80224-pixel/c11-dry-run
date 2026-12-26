"""Tiny chronological LightGBM candidate proxy baseline, NOT native FreqAI or a wallet.
Frozen Oct train/validation, Nov one-time holdout. No parameter search on November.
Use only explicit feature dictionary; no identity, baseline decision or P&L inputs.
"""
import argparse,json
from pathlib import Path
from datetime import datetime,timezone
import numpy as np
from baseline_labels import sha
from lightgbm import LGBMRegressor

def boundary(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()*1000)

def partition(rows,horizon=60):
    train_end=boundary('2026-10-25T00:00:00')
    val_end=boundary('2026-11-01T00:00:00')
    train=[];val=[];test=[]
    for r in rows:
        l=r['future_proxy_labels_not_features'].get(str(horizon));E=r['candidate_E']
        if not l or not r['causal_features_only']:continue
        if E<train_end and l['exit_bar_close_E']<train_end:train.append(r)
        elif train_end<=E<val_end and l['exit_bar_close_E']<val_end:val.append(r)
        elif E>=val_end:test.append(r)
    return train,val,test

def measure(rows,scores,threshold,h):
    labels=[r['future_proxy_labels_not_features'][str(h)] for r in rows]
    y=np.asarray([l['net_bps_fee_plus_10bps_each_side'] for l in labels])
    tail=np.asarray([l['favorable_pct']>=5 for l in labels]);chosen=np.asarray(scores)>=threshold
    return {'events':len(rows),'selected':int(chosen.sum()),'sum_proxy_bps':float(y[chosen].sum()),'mean_proxy_bps':float(y[chosen].mean()) if chosen.any() else None,'negative_selected':int((y[chosen]<0).sum()),'positive_selected':int((y[chosen]>0).sum()),'tail5pct_selected':int((chosen&tail).sum()),'tail5pct_total':int(tail.sum())}

def run(panel):
    obj=json.loads(panel.read_text());train,val,test=partition(obj['rows']);assert train and val and test
    keys=sorted(train[0]['causal_features_only'])
    assert all(set(r['causal_features_only'])==set(keys) for r in train+val+test)
    def X(rs):return np.asarray([[float(v) if (v:=r['causal_features_only'][k]) is not None else np.nan for k in keys] for r in rs])
    def Y(rs):return np.asarray([r['future_proxy_labels_not_features']['60']['net_bps_fee_plus_10bps_each_side'] for r in rs])
    # Frozen small-capacity pilot, separate from native FreqAI production route.
    model=LGBMRegressor(n_estimators=40,max_depth=3,num_leaves=7,min_child_samples=20,learning_rate=.05,reg_lambda=5.,n_jobs=1,verbosity=-1,random_state=17,deterministic=True,force_col_wise=True)
    model.fit(X(train),Y(train))
    tr=model.predict(X(train));v=model.predict(X(val));t=model.predict(X(test))
    cuts=[-np.inf,*np.quantile(tr,[.2,.4,.6])]
    validation=[measure(val,v,c,60) for c in cuts]
    # Choose on validation only; no change of candidate threshold using test.
    chosen=max(range(len(cuts)),key=lambda i:validation[i]['sum_proxy_bps'])
    return {'schema':'C11_CANDIDATE_PROXY_PILOT_V1','scope':'60m delayed buy/hold proxy, fee+10bps slippage per side, not wallet, FreqAI native or real profit. Test is not tuning input.','panel_sha256':sha(panel),'features':keys,'train_count':len(train),'validation_count':len(val),'november_count':len(test),'thresholds':[None if not np.isfinite(c) else float(c) for c in cuts],'chosen_policy_index':chosen,'validation':validation,'test_no_filter':measure(test,t,-np.inf,60),'test_frozen_policy':measure(test,t,cuts[chosen],60)}
def main():
    p=argparse.ArgumentParser();p.add_argument('--panel',type=Path,required=True);p.add_argument('--expected-sha',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if sha(a.panel)!=a.expected_sha:raise ValueError('panel hash mismatch')
    if not a.output.resolve().is_relative_to((Path(__file__).resolve().parents[2]/'receipts').resolve()):raise ValueError('owner only')
    d=run(a.panel)
    with a.output.open('x') as f:json.dump(d,f,allow_nan=False,indent=2)
    print(json.dumps({k:d[k] for k in ('train_count','validation_count','november_count','chosen_policy_index','test_no_filter','test_frozen_policy')}))
if __name__=='__main__':main()
