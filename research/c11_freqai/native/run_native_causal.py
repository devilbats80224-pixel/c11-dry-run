"""Native FreqAI rolling model on explicit read-only OHLCV input; no exchange."""
import argparse, hashlib, json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pandas as pd
from freqtrade.enums import RunMode
from freqtrade.configuration.config_validation import FreqtradeValidator
from freqtrade.config_schema.config_schema import CONF_SCHEMA
from freqtrade.freqai.data_kitchen import FreqaiDataKitchen
from freqtrade.freqai.prediction_models.LightGBMRegressor import LightGBMRegressor
from c11_freqai_strategy import C11CausalFreqAI,validate_frame,price_risk_target,attach_exact_panel,PANEL_COLUMNS

M=60_000
ROOT=Path('/fixture')

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def read_input(path,step):
    df=pd.read_feather(path)[['date','open','high','low','close','volume']].copy()
    df.date=pd.to_datetime(df.date,utc=True,errors='raise');validate_frame(df,step)
    return df

def synthetic_frames():
    date=pd.date_range('2024-01-01','2024-01-05',freq='1min',inclusive='left',tz='UTC')
    t=np.arange(len(date),dtype=float);close=100+.002*t+.7*np.sin(t/33)+.2*np.sin(t/5)
    df=pd.DataFrame(dict(date=date,open=close-.02,high=close+.08,low=close-.08,close=close,volume=100+np.sin(t/7)))
    config={'1m':df}
    for tf in ('5m','15m'):
        n=int(tf[:-1]); f=df.set_index('date').resample(f'{n}min',label='left',closed='left').agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum'}).reset_index()
        config[tf]=f
    return config

def decimal_volume_sum(values):
    # Exchange decimal quantities serialized as binary floats are summed in
    # their canonical decimal representation, then converted once. Exact
    # equality is still mandatory; no floating tolerance is introduced.
    return float(sum((Decimal(str(v)) for v in values),Decimal(0)))

def verify_multiscale(frames):
    base=frames['1m'].set_index('date');counts={}
    fields=['open','high','low','close','volume']
    for tf,n in [('5m',5),('15m',15)]:
        grouped=base.resample(f'{n}min',label='left',closed='left')
        complete=grouped.size()==n
        aggregate=grouped.agg({'open':'first','high':'max','low':'min','close':'last','volume':decimal_volume_sum}).loc[complete]
        if len(aggregate)==0:raise ValueError('no complete multiscale source')
        original=frames[tf].set_index('date').reindex(aggregate.index)
        if original[fields].isna().any().any() or not np.equal(aggregate[fields].to_numpy(),original[fields].to_numpy()).all():
            raise ValueError('independent multiscale OHLCV mismatch')
        counts[tf]=len(aggregate)
    return counts


def setup(frames,pair,timerange,identifier):
    config={'user_data_dir':ROOT,'strategy':'C11CausalFreqAI','timeframe':'1m','timerange':timerange,'dry_run':True,
        'exchange':{'name':'binance','pair_whitelist':[pair]},'c11_target':{'horizon':15,'risk_penalty':.5,'fee_rate':.0004},
        'freqai':{'enabled':True,'identifier':identifier,'train_period_days':1,'backtest_period_days':1,'save_backtest_models':False,
          'activate_tensorboard':False,'data_kitchen_thread_count':1,'feature_parameters':{'include_timeframes':['1m','5m','15m'],
          'include_corr_pairlist':[],'indicator_periods_candles':[5,15],'label_period_candles':15,'include_shifted_candles':1,
          'DI_threshold':0,'principal_component_analysis':False,'use_SVM_to_remove_outliers':False,'use_DBSCAN_to_remove_outliers':False},
          'data_split_parameters':{'test_size':0,'shuffle':False,'random_state':17},
          'model_training_parameters':{'n_estimators':32,'num_leaves':15,'min_child_samples':20,'learning_rate':.08,'n_jobs':1,'verbosity':-1,'random_state':17}}}
    FreqtradeValidator({'definitions':CONF_SCHEMA['definitions'],'$ref':'#/definitions/freqai'}).validate(config['freqai'])
    config_path=ROOT/f'{identifier}-config.json';config_path.write_text(json.dumps(config,default=str,sort_keys=True)+'\n'); config['config_files']=[str(config_path)]
    strategy=C11CausalFreqAI(config)
    strategy.dp=SimpleNamespace(runmode=RunMode.BACKTEST,get_pair_dataframe=lambda pair,timeframe,**kw:frames[timeframe].copy())
    return config,strategy

def first_causal_checks(frames,config,strategy,pair):
    frame=frames['1m']; baseline=price_risk_target(frame)
    assert baseline['&-risk_return'].tail(15).isna().all()
    # Mutation strictly after cutoff cannot alter past raw/native FreqAI % features.
    cutoff=frame.date.iloc[len(frame)//2]
    changed={tf:f.copy() for tf,f in frames.items()}
    for tf,f in changed.items():
        mask=f.date>=cutoff
        f.loc[mask,['open','high','low','close']]*=2
        f.loc[mask,'volume']*=2
    dk=FreqaiDataKitchen(config,False,pair)
    before=dk.use_strategy_to_populate_indicators(strategy,prediction_dataframe=frame,pair=pair)
    old=strategy.dp;strategy.dp=SimpleNamespace(runmode=RunMode.BACKTEST,get_pair_dataframe=lambda pair,timeframe,**kw:changed[timeframe].copy())
    try:after=dk.use_strategy_to_populate_indicators(strategy,prediction_dataframe=changed['1m'],pair=pair)
    finally:strategy.dp=old
    cols=[c for c in before if c.startswith('%')]
    assert cols and cols==[c for c in after if c.startswith('%')]
    # Strictly before cutoff includes a 15m buffer for informative candle overlap.
    bound=cutoff-pd.Timedelta(minutes=15)
    pd.testing.assert_frame_equal(before.loc[before.date<bound,cols],after.loc[after.date<bound,cols],check_exact=True)
    # Independently test label risk arithmetic and exact future gap refusal.
    p=frame.iloc[:25].copy(); expected=(p.close.iloc[15]/p.open.iloc[1]-1)-.5*max(0,1-p.low.iloc[1:16].min()/p.open.iloc[1])-.0008
    assert abs(price_risk_target(p)['&-risk_return'].iloc[0]-expected)<1e-12
    gap=p.drop(p.index[2]).reset_index(drop=True);assert pd.isna(price_risk_target(gap)['&-risk_return'].iloc[0])
    # Exact source close vs observation timestamps: do not backfill a row
    # arriving just after the Freqtrade candle-close decision.
    from c11_freqai_strategy import PANEL_FEATURES
    ms=int(frame.date.iloc[0].timestamp()*1000)+M;symbol=pair.replace('/','').split(':')[0]
    panel=pd.DataFrame([[symbol,ms,ms,ms+M,True,True,*([.2]*len(PANEL_FEATURES))],
                        [symbol,ms+M,ms+M+1,ms+2*M,True,True,*([.2]*len(PANEL_FEATURES))]],columns=PANEL_COLUMNS)
    attached=attach_exact_panel(frame.iloc[:3],panel,pair=pair)
    assert attached.c11_eligible.tolist()==[True,False,False] and attached['%-c11_oi_change'].isna().tolist()==[False,True,True]
    return len(cols)

def main():
    p=argparse.ArgumentParser();p.add_argument('--synthetic',action='store_true');p.add_argument('--pair',default='BTC/USDT:USDT');p.add_argument('--timerange',default='20240103-20240105');p.add_argument('--one');p.add_argument('--five');p.add_argument('--fifteen');args=p.parse_args()
    if args.synthetic:
        frames=synthetic_frames();pins={};ident='c11-causal-synthetic-v1'
    else:
        paths={tf:Path(path) for tf,path in [('1m',args.one),('5m',args.five),('15m',args.fifteen)]}
        pins={tf:sha(path) for tf,path in paths.items()}
        frames={tf:read_input(path,step) for (tf,path),step in zip(paths.items(),(M,5*M,15*M),strict=True)}
        identity={'source':pins,'period':args.timerange,'pair':args.pair,'strategy_sha':sha(Path(__file__).with_name('c11_freqai_strategy.py')),'runner_sha':sha(Path(__file__))}
        ident='c11-causal-raw-'+hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:20]
    # Bound compute to the exact two train/test days, with 1+ day warmup.
    from freqtrade.configuration import TimeRange
    tr=TimeRange.parse_timerange(args.timerange)
    start=pd.Timestamp(tr.startdt)-pd.Timedelta(days=2);stop=pd.Timestamp(tr.stopdt)
    frames={tf:f.loc[(f.date>=start)&(f.date<stop)].reset_index(drop=True) for tf,f in frames.items()}
    for tf,step in [('1m',M),('5m',5*M),('15m',15*M)]:validate_frame(frames[tf],step)
    scale_counts=verify_multiscale(frames)
    config,strategy=setup(frames,args.pair,args.timerange,ident)
    features=first_causal_checks(frames,config,strategy,args.pair)
    strategy.freqai=LightGBMRegressor(config)
    result=strategy.populate_indicators(frames['1m'],{'pair':args.pair})
    mask=(result.date>=pd.Timestamp(tr.startdt))&(result.date<pd.Timestamp(tr.stopdt));window=result.loc[mask];valid=window.loc[window.do_predict==1,'&-risk_return']
    windows=len(list((ROOT/'models'/ident/'backtesting_predictions').glob('*.feather')))
    assert windows==2 and len(window)==2880 and len(valid)>=.95*len(window) and np.isfinite(valid).all() and float(valid.std())>0,(windows,len(window),len(valid))
    receipt=dict(schema='c11-native-freqai-causal-proof-v1',synthetic=args.synthetic,source_sha=pins,period=args.timerange,pair=args.pair,
                 native_model='LightGBMRegressor',native_walk_forward_windows=windows,feature_count=features,feature_suffix_mutation_pass=True,
                 exact_multiscale_counts=scale_counts,model_identifier=ident,
                 label_gap_and_risk_pass=True,panel_late_observation_held=True,out_of_sample_rows=len(window),valid_predictions=len(valid),
                 native_trade_backtest_executed=False,actual_c11_wallet_evaluation=False,net_return_claim=False)
    print(json.dumps(receipt,sort_keys=True));(ROOT/f'{ident}-receipt.json').write_text(json.dumps(receipt,sort_keys=True)+'\n')

if __name__=='__main__':main()
