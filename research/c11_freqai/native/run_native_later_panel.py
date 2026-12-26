"""Native FreqAI rolling research for one dynamic OI candidate symbol.
C11 owns dynamic admission; each symbol uses exact historical known features.
No model-ready prediction silently becomes an entry veto or fabricated score.
"""
import hashlib,json
from pathlib import Path
from types import SimpleNamespace
import numpy as np,pandas as pd
from freqtrade.enums import RunMode
from freqtrade.configuration import TimeRange
from freqtrade.freqai.prediction_models.LightGBMRegressorMultiTarget import LightGBMRegressorMultiTarget
from run_native_causal import ROOT,M,read_input,verify_multiscale,setup,sha,first_causal_checks
from run_native_multihead import C11NativeMultihead
from native_multihead_targets import bind_c11_features,configure_multihead,build_targets

START=1797696000-120
STOP=1797955200-120

class C11NativeDynamicPanel(C11NativeMultihead):
    def feature_engineering_standard(self,dataframe,metadata,**kwargs):
        panel=pd.read_parquet(ROOT/'panel.parquet')
        return bind_c11_features(dataframe,panel,self.config['research_c11_feature_keys'])

def main():
    proof=json.loads((ROOT/'inputs.json').read_text())
    if not all(sha(ROOT/n)==h for n,h in proof['raw_files'].items()):raise ValueError('temporary source hash mismatch')
    if proof['exact_preoffer_matches']!=len(proof['offer_scope']):raise ValueError('source admission proof')
    symbol=proof['symbol']; pair=symbol[:-4]+'/USDT:USDT'
    identity={'input_sha':sha(ROOT/'inputs.json'),'offer_receipt':proof['owner_feature_receipt'],'symbol':symbol,'period':f'{START}-{STOP}','source':{n:sha(ROOT/n) for n in ('run_native_later_panel.py','run_native_multihead.py','native_multihead_targets.py','run_native_causal.py','c11_freqai_strategy.py')}}
    ident='c11-native-oi-'+hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:20]
    tr=TimeRange.parse_timerange(identity['period']);begin=pd.Timestamp(tr.startdt);end=pd.Timestamp(tr.stopdt)
    frames={}
    for tf,delta in [('1m',M),('5m',5*M),('15m',15*M)]:
        raw=read_input(ROOT/f'{tf}.feather',delta)
        frames[tf]=raw.loc[(raw.date>=begin-pd.Timedelta(days=3))&(raw.date<end+pd.Timedelta(minutes=242))].reset_index(drop=True)
    scales=verify_multiscale(frames)
    config,old=setup(frames,pair,identity['period'],ident)
    config=configure_multihead(config);config['strategy']='C11NativeDynamicPanel'
    config['freqai']['train_period_days']=2
    config['research_c11_feature_keys']=proof['feature_keys']
    (ROOT/f'{ident}-config.json').write_text(json.dumps(config,default=str,sort_keys=True)+'\n')
    strategy=C11NativeDynamicPanel(config)
    strategy.dp=SimpleNamespace(runmode=RunMode.BACKTEST,get_pair_dataframe=lambda pair,timeframe,**kw:frames[timeframe].copy())
    # Test suffix mutation and original native feature/time guard; all additional
    # fields were independently matched against the exact original offer panel.
    feature_count=first_causal_checks(frames,config,strategy,pair)
    strategy.freqai=LightGBMRegressorMultiTarget(config)
    out=strategy.populate_indicators(frames['1m'],{'pair':pair})
    labels=[f'&-h{h}_{k}' for h in (60,240) for k in ('downside','tail5','tail10')]
    indexed=out.set_index('date')
    rows=[]
    for item in proof['offer_scope']:
        t=pd.to_datetime(item['feature_cutoff_E']-M,unit='ms',utc=True)
        rec={**item,'symbol':symbol,'status':'held'}
        if t in indexed.index:
            r=indexed.loc[t]
            if int(r['do_predict'])==1 and np.isfinite([float(r[k]) for k in labels]).all():
                rec['status']='ready';rec['predictions']={k:float(r[k]) for k in labels}
        rows.append(rec)
    windows=len(list((ROOT/'models'/ident/'backtesting_predictions').glob('*.feather')))
    if windows!=3:raise ValueError('native rolling window count')
    # No later realized labels or P&L enter candidate score output.
    result={'schema':'C11_NATIVE_OI_MULTIHEAD_OFFER_V1','identity':identity,'feature_count':feature_count,'input_features':proof['feature_keys'],'windows':windows,
            'exact_original_feature_matches':proof['exact_preoffer_matches'],'offers':rows,'scales':scales,'actual_c11_wallet_evaluation':False,'net_return_claim':False}
    (ROOT/'native-oi-offer-receipt.json').write_text(json.dumps(result,sort_keys=True,allow_nan=False)+'\n')
    print(json.dumps({'symbol':symbol,'feature_count':feature_count,'windows':windows,'ready':sum(r['status']=='ready' for r in rows),'total':len(rows)}))
if __name__=='__main__':main()
