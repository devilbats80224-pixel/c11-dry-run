"""Forward price opportunities and adverse excursion, never actual fills.
Input date is 1m open; row closes at E. Enter at open E+1m (row i+2).
No future feature is created; incomplete horizon has no training label.
"""
import numpy as np
import pandas as pd

def build_targets(frame,horizons=(60,240)):
    ms=pd.to_datetime(frame.date,utc=True,errors='raise').astype('datetime64[ms, UTC]').astype('int64')
    if not ms.is_monotonic_increasing or not ms.is_unique or (ms%60000!=0).any():raise ValueError('minute timestamps')
    df=frame.copy()
    entry=df.open.shift(-2)
    high=df.high.shift(-2);low=df.low.shift(-2)
    for h in horizons:
        if type(h) is not int or not 1<=h<=240:raise ValueError('horizon')
        max_hi=high.iloc[::-1].rolling(h,min_periods=h).max().iloc[::-1]
        min_lo=low.iloc[::-1].rolling(h,min_periods=h).min().iloc[::-1]
        known=(ms.shift(-(h+1))-ms==(h+1)*60000)&(entry>0)&max_hi.notna()&min_lo.notna()
        fav=(max_hi/entry-1)*100
        adverse=((1-min_lo/entry)*100).clip(lower=0)
        df[f'&-h{h}_downside']=adverse.where(known)
        df[f'&-h{h}_tail5']=(fav>=5).astype(float).where(known)
        df[f'&-h{h}_tail10']=(fav>=10).astype(float).where(known)
    return df

def configure_multihead(config):
    from copy import deepcopy
    cfg=deepcopy(config)
    cfg['strategy']='C11NativeMultihead'
    cfg['freqai']['feature_parameters']['label_period_candles']=241
    cfg['freqai']['model_training_parameters'].update(n_estimators=32,num_leaves=7,max_depth=3)
    return cfg

def bind_c11_features(frame,panel,keys):
    """Exact candle-date join; no future-aware reindex/interpolation.
    Each panel row already carries the independently validated closed-minute
    feature observation. Missing rows stay missing for FreqAI's quality gate.
    """
    keys=list(keys)
    if 'date' in keys or not keys or len(keys)!=len(set(keys)) or set(panel)!=set(['date',*keys]):raise ValueError('causal feature schema')
    pdts=pd.to_datetime(panel.date,utc=True,errors='raise')
    fdt=pd.to_datetime(frame.date,utc=True,errors='raise')
    if pdts.duplicated().any() or fdt.duplicated().any():raise ValueError('duplicate causal dates')
    p=panel.copy();p.index=pd.DatetimeIndex(pdts)
    o=frame.copy();idx=pd.DatetimeIndex(fdt)
    for k in keys:
        if not isinstance(k,str) or k.startswith(('&','%')):raise ValueError('invalid feature key')
        v=pd.to_numeric(p[k],errors='raise')
        if np.isinf(v.to_numpy(dtype=float)).any():raise ValueError('infinite feature')
        o['%-c11-'+k]=v.reindex(idx).to_numpy(dtype=float)
    return o
