"""Native FreqAI research strategy; never use this fixture as live C11 execution.

OHLCV features are closed-candle causal; optional C11 panel accepts only
exact symbol+E+source observation custody available at that decision cutoff.
Targets are forward price-risk proxies, not settled or accepted-trade P&L.
"""
from pathlib import Path
import numpy as np
import pandas as pd
from freqtrade.strategy import IStrategy, DecimalParameter

M=60_000
PANEL_FEATURES=('oi_change','rpd_score','loss_atr15','guard_atr5','guard_multiplier','signed_er','previous_signed_er')
PANEL_COLUMNS=('symbol','end_ms','observed_ms','valid_until_ms','known','eligible',*PANEL_FEATURES)


def _utc_ms(date):
    parsed=pd.to_datetime(date,utc=True,errors='raise')
    return parsed.astype('datetime64[ms, UTC]').astype('int64')


def validate_frame(dataframe,step_ms):
    required={'date','open','high','low','close','volume'}
    if not required <= set(dataframe.columns) or dataframe.empty:
        raise ValueError('causal OHLCV schema')
    ms=_utc_ms(dataframe.date)
    if not ms.is_monotonic_increasing or not ms.is_unique or (ms%step_ms!=0).any():
        raise ValueError('causal OHLCV clock')
    values=dataframe[['open','high','low','close','volume']].to_numpy(dtype=float)
    o,h,l,c,v=values.T
    if not np.isfinite(values).all() or not ((l>0)&(l<=np.minimum(o,c))&(np.maximum(o,c)<=h)&(v>=0)).all():
        raise ValueError('causal OHLCV values')
    return ms


def price_risk_target(dataframe,horizon=15,risk_penalty=.5,fee_rate=.0004):
    """One next-open proxy, forward H complete 1m bars, unlevered return.

    MAE penalizes the worst forward low; fees are configurable round-trip
    proxy only. This is not actual trade execution, funding or C11 native exit.
    """
    if type(horizon) is not int or not 1<=horizon<=120 or not (0<=risk_penalty<=4 and 0<=fee_rate<.01):
        raise ValueError('target configuration')
    df=dataframe.copy(); ms=validate_frame(df,M)
    entry=df.open.shift(-1); end=df.close.shift(-horizon)
    lows=pd.concat([df.low.shift(-k) for k in range(1,horizon+1)],axis=1)
    adverse=(1-lows.min(axis=1,skipna=False)/entry).clip(lower=0)
    target=end/entry-1-risk_penalty*adverse-2*fee_rate
    contiguous=(ms.shift(-horizon)-ms)==horizon*M
    df['&-risk_return']=target.where(contiguous & entry.notna() & end.notna())
    return df


def attach_exact_panel(dataframe,panel,*,pair,decision_cutoff_ms=0):
    """No forward fill or guessing unavailable C11 rows. Candidate flags separate.

    Freqtrade date=open; features on row are usable at candle close E. A
    panel observation after E cannot be used by ordinary candle backtest.
    `decision_cutoff_ms` intentionally must be zero here: actual subminute
    C11 replay with source observation and execution clocks is a separate path.
    """
    if decision_cutoff_ms!=0 or tuple(panel.columns)!=PANEL_COLUMNS:
        raise ValueError('C11 panel schema/cutoff')
    df=dataframe.copy(); ms=validate_frame(df,M); symbol=pair.replace('/','').split(':')[0]
    rows=panel.loc[panel.symbol==symbol].copy()
    for k in ('end_ms','observed_ms','valid_until_ms'):
        if not pd.api.types.is_integer_dtype(rows[k].dtype): raise ValueError('C11 panel clock type')
    if rows.end_ms.duplicated().any() or (rows.end_ms%M!=0).any():raise ValueError('C11 duplicate/alignment')
    if not pd.api.types.is_bool_dtype(rows.known.dtype) or not pd.api.types.is_bool_dtype(rows.eligible.dtype):
        raise ValueError('C11 known eligibility type')
    if (rows.eligible & ~rows.known).any():raise ValueError('C11 false eligibility')
    valid=rows.known & (rows.end_ms>0) & (rows.observed_ms==rows.end_ms) & (rows.end_ms<rows.valid_until_ms)
    numbers=rows[list(PANEL_FEATURES)].apply(pd.to_numeric,errors='raise')
    if not np.isfinite(numbers.loc[valid].to_numpy(dtype=float)).all():raise ValueError('C11 known feature values')
    rows[list(PANEL_FEATURES)]=numbers.where(valid,axis=0)
    rows['c11_eligible']=rows.eligible & valid
    rows['c11_known_at_close']=valid
    rows=rows.set_index('end_ms')
    ends=pd.Index(ms.to_numpy()+M)
    for feature in PANEL_FEATURES:df['%-c11_'+feature]=rows[feature].reindex(ends).to_numpy()
    df['c11_eligible']=rows.c11_eligible.reindex(ends).fillna(False).to_numpy(dtype=bool)
    df['c11_known_at_close']=rows.c11_known_at_close.reindex(ends).fillna(False).to_numpy(dtype=bool)
    return df


class C11CausalFreqAI(IStrategy):
    INTERFACE_VERSION=3
    timeframe='1m'
    can_short=False
    process_only_new_candles=True
    startup_candle_count=30
    minimal_roi={'0':.03}
    stoploss=-.02
    prediction_threshold=DecimalParameter(0.000,0.02,default=0.002,decimals=4,space='buy')

    def feature_engineering_expand_all(self,dataframe,period,metadata,**kwargs):
        df=dataframe.copy()
        df['%-sma_relative']=df.close/df.close.rolling(period).mean()-1
        df['%-return_volatility']=df.close.pct_change().rolling(period).std()
        return df
    def feature_engineering_expand_basic(self,dataframe,metadata,**kwargs):
        df=dataframe.copy()
        df['%-closed_return']=df.close.pct_change()
        df['%-closed_range']=(df.high-df.low)/df.close
        df['%-closed_body']=(df.close-df.open)/df.open
        df['%-volume_change']=df.volume.pct_change().replace([np.inf,-np.inf],np.nan)
        return df
    def feature_engineering_standard(self,dataframe,metadata,**kwargs):
        df=dataframe.copy()
        # Raw first model intentionally uses every complete eligible candle;
        # C11 eligibility is a separate later wallet/replay gate, not a target.
        if self.config.get('c11_causal_panel_path'):
            panel=pd.read_parquet(Path(self.config['c11_causal_panel_path']))
            df=attach_exact_panel(df,panel,pair=metadata['pair'])
        return df
    def set_freqai_targets(self,dataframe,metadata,**kwargs):
        p=self.config.get('c11_target',{})
        return price_risk_target(dataframe,p.get('horizon',15),p.get('risk_penalty',.5),p.get('fee_rate',.0004))
    def populate_indicators(self,dataframe,metadata):
        return self.freqai.start(dataframe,metadata,self)
    def populate_entry_trend(self,dataframe,metadata):
        # Research-only threshold to be optimized on training/validation in
        # native Hyperopt; not a substitute for C11 admission/execution.
        mask=(dataframe.do_predict==1)&(dataframe['&-risk_return']>self.prediction_threshold.value)&(dataframe.volume>0)
        if 'c11_eligible' in dataframe:mask &= dataframe.c11_eligible
        dataframe.loc[mask,'enter_long']=1
        return dataframe
    def populate_exit_trend(self,dataframe,metadata):
        dataframe.loc[(dataframe.do_predict==1)&(dataframe['&-risk_return']<0),'exit_long']=1
        return dataframe
