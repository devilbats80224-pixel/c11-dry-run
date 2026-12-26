"""Actual native FreqAI multi-target mechanism on pinned public candles.
Not C11 wallet or final sizing. No exchange or network access.
"""
import argparse,hashlib,json
from pathlib import Path
from types import SimpleNamespace
import numpy as np,pandas as pd
from freqtrade.enums import RunMode
from freqtrade.configuration import TimeRange
from freqtrade.freqai.prediction_models.LightGBMRegressorMultiTarget import LightGBMRegressorMultiTarget
from run_native_causal import read_input,verify_multiscale,setup,sha,M,ROOT,first_causal_checks
from c11_freqai_strategy import C11CausalFreqAI
from native_multihead_targets import build_targets,configure_multihead

class C11NativeMultihead(C11CausalFreqAI):
    def set_freqai_targets(self,dataframe,metadata,**kwargs):
        return build_targets(dataframe)

def main():
    p=argparse.ArgumentParser();p.add_argument('--pair',required=True);p.add_argument('--timerange',required=True)
    for tf in ('one','five','fifteen'):
        p.add_argument('--'+tf,required=True);p.add_argument('--'+tf+'-sha',required=True)
    a=p.parse_args()
    items=[('1m',a.one,a.one_sha,M),('5m',a.five,a.five_sha,5*M),('15m',a.fifteen,a.fifteen_sha,15*M)]
    pins={tf:sha(Path(path)) for tf,path,expected,step in items}
    if any(pins[tf]!=expected for tf,path,expected,step in items):raise ValueError('source pin drift')
    tr=TimeRange.parse_timerange(a.timerange);start=pd.Timestamp(tr.startdt);stop=pd.Timestamp(tr.stopdt)
    if stop-start!=pd.Timedelta(days=2):raise ValueError('two rolling windows')
    frames={}
    for tf,path,expected,step in items:
        f=read_input(Path(path),step)
        frames[tf]=f.loc[(f.date>=start-pd.Timedelta(days=2))&(f.date<stop+pd.Timedelta(minutes=242))].reset_index(drop=True)
    scale_counts=verify_multiscale(frames)
    identity={'source':pins,'period':a.timerange,'pair':a.pair,'code':{k:sha(Path(__file__).with_name(k)) for k in ('run_native_multihead.py','native_multihead_targets.py','run_native_causal.py','c11_freqai_strategy.py')}}
    ident='c11-multihead-'+hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:20]
    config,old=setup(frames,a.pair,a.timerange,ident)
    config=configure_multihead(config)
    (ROOT/f'{ident}-config.json').write_text(json.dumps(config,default=str,sort_keys=True)+'\n')
    strategy=C11NativeMultihead(config)
    strategy.dp=SimpleNamespace(runmode=RunMode.BACKTEST,get_pair_dataframe=lambda pair,timeframe,**kw:frames[timeframe].copy())
    # Same exact closed-feature suffix mutation check as the original native
    # fixture; independent target test and causal window labels separate.
    features=first_causal_checks(frames,config,strategy,a.pair)
    strategy.freqai=LightGBMRegressorMultiTarget(config)
    result=strategy.populate_indicators(frames['1m'],{'pair':a.pair})
    actual=build_targets(frames['1m'])
    labels=[c for c in actual if c.startswith('&-')]
    window=result.loc[(result.date>=start)&(result.date<stop)].copy()
    truth=actual.set_index('date')[labels].reindex(window.date)
    valid=(window.do_predict==1).to_numpy()&truth.notna().all(axis=1).to_numpy()
    predictions=window[labels].to_numpy(float)
    if len(window)!=2880 or valid.sum()<2736 or not np.isfinite(predictions[valid]).all():raise ValueError('native OOS coverage')
    sums={}
    for j,k in enumerate(labels):
        y=truth[k].to_numpy(float);p=predictions[:,j]
        const=np.zeros(len(window),float)
        h=int(k.split('_')[0].split('h')[1])
        for day in range(2):
            e=start+pd.Timedelta(days=day)
            # Every training label ends strictly before day's first inference.
            tr_mask=(actual.date>=e-pd.Timedelta(days=1))&(actual.date+pd.to_timedelta(h+1,unit='min')<e)
            q=actual.loc[tr_mask,k].dropna()
            if q.empty:raise ValueError('empty rolling constant baseline')
            const[(window.date>=e)&(window.date<e+pd.Timedelta(days=1))]=float(q.mean())
        if 'tail' in k:p=np.clip(p,0,1)
        s=float(np.mean((p[valid]-y[valid])**2));b=float(np.mean((const[valid]-y[valid])**2))
        sums[k]={'model_mse':s,'constant_mse':b,'valid':int(valid.sum()),'observed_mean':float(y[valid].mean())}
    windows=len(list((ROOT/'models'/ident/'backtesting_predictions').glob('*.feather')))
    if windows!=2:raise ValueError('native model windows')
    receipt={'schema':'c11-native-multihead-mechanism-v1','identity':identity,'native_model':'LightGBMRegressorMultiTarget','windows':windows,'predicted_rows':int(valid.sum()),'feature_count':features,'exact_multiscale_counts':scale_counts,'metrics':sums,'actual_c11_wallet_evaluation':False,'net_return_claim':False}
    print(json.dumps(receipt,sort_keys=True))
    (ROOT/f'{ident}-receipt.json').write_text(json.dumps(receipt,sort_keys=True)+'\n')
if __name__=='__main__':main()
