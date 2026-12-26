"""Frozen causal tail/downside sizing hypothesis, not real trades.
Train only on predeclared October data. Restrict multiplier to [0.5, 1].
The native wallet must additionally enforce matched cumulative risk budget,
capital/leverage, executable precision/fees and existing entry decisions.
"""
import argparse,json
from pathlib import Path
import numpy as np
from lightgbm import LGBMClassifier
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import Ridge
from multihead_candidate_model import split,payload,PARAMS
from baseline_labels import sha

H=60

def score_values(p5,p10,downside):
    p5=np.clip(np.asarray(p5,float),0,1)
    p10=np.minimum(p5,np.clip(np.asarray(p10,float),0,1))
    return (5*p5+5*p10)/np.maximum(2,np.asarray(downside,float))

def scale_scores(score,q20,q80):
    if not np.isfinite([q20,q80]).all() or q80<=q20:raise ValueError('invalid frozen scale')
    return .5+.5*np.clip((np.asarray(score,float)-q20)/(q80-q20),0,1)

def train(panel,diagnostic):
    rows=json.loads(panel.read_text())['rows'];d=json.loads(diagnostic.read_text())
    if d['panel_sha256']!=sha(panel):raise ValueError('diagnostic parent mismatch')
    selected={t:d['horizons']['60']['targets'][t]['selected_validation'] for t in ('tail5','tail10','downside')}
    if selected!={'tail5':'small_tree','tail10':'small_tree','downside':'regularized_linear'}:raise ValueError('frozen model choice drift')
    tr,val,_=split(rows,H);keys=sorted(tr[0]['causal_features_only'])
    def X(rs):
        if not all(set(r['causal_features_only'])==set(keys) for r in rs):raise ValueError('feature schema')
        return np.asarray([[np.nan if r['causal_features_only'][k] is None else float(r['causal_features_only'][k]) for k in keys] for r in rs])
    models={'tail5':LGBMClassifier(**PARAMS),'tail10':LGBMClassifier(**PARAMS),'downside':make_pipeline(SimpleImputer(strategy='median'),StandardScaler(),Ridge(alpha=20.))}
    xt=X(tr)
    for t,model in models.items():model.fit(xt,[payload(r,H,t) for r in tr])
    def calc(rs):
        x=X(rs)
        return score_values(models['tail5'].predict_proba(x)[:,1],models['tail10'].predict_proba(x)[:,1],models['downside'].predict(x))
    lo,hi=map(float,np.quantile(calc(tr),[.2,.8]))
    plan={'schema':'C11_FROZEN_TAIL_SIZE_V1','panel_sha256':sha(panel),'model_diagnostic_sha256':sha(diagnostic),
          'source_sha256':sha(Path(__file__)),'train_rows':len(tr),'validation_rows':len(val),'target_horizon':60,'feature_keys':keys,
          'score':'(5*p5+5*min(p5,p10))/max(2,predicted_downside_pct)', 'train_q20':lo,'train_q80':hi,
          'multiplier_min':.5,'multiplier_max':1.,'max_cumulative_fraction_of_original_planned_risk':.75,
          'matched_control':.75,'scope':'Frozen before later block. No actual wallet or live approval. Native sizing enforces same cumulative total risk and original capital/precision; no inconsistent sizing or assumed fills.'}
    return plan,calc

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--panel',type=Path,required=True);p.add_argument('--panel-sha',required=True)
    p.add_argument('--diagnostic',type=Path,required=True);p.add_argument('--diagnostic-sha',required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--plan',type=Path);p.add_argument('--plan-sha')
    p.add_argument('--score-panel',type=Path);p.add_argument('--score-sha');a=p.parse_args()
    if sha(a.panel)!=a.panel_sha or sha(a.diagnostic)!=a.diagnostic_sha:raise ValueError('model input pin')
    if not a.output.resolve().is_relative_to((Path(__file__).resolve().parents[2]/'receipts').resolve()):raise ValueError('owner output')
    plan,calc=train(a.panel,a.diagnostic)
    if a.score_panel:
        if not a.plan or sha(a.plan)!=a.plan_sha or sha(a.score_panel)!=a.score_sha or json.loads(a.plan.read_text())!=plan:raise ValueError('frozen plan/source mismatch')
        obj=json.loads(a.score_panel.read_text())
        rows=obj['rows'];score=calc(rows);scales=scale_scores(score,plan['train_q20'],plan['train_q80'])
        result={'plan_sha256':a.plan_sha,'candidate_panel_sha256':a.score_sha,'scope':'Score only; no wallet or realized outcomes.','rows':[{'symbol':r['symbol'],'candidate_E':r['candidate_E'],'score':float(v),'multiplier_request':float(w)} for r,v,w in zip(rows,score,scales,strict=True)]}
    else:result=plan
    with a.output.open('x') as f:json.dump(result,f,indent=2,allow_nan=False)
    print('receipt',sha(a.output))
if __name__=='__main__':main()
