"""Native Hyperopt threshold mechanics using real public futures OHLCV/funding.

Not C11's wallet, native strategy is 1x and the fee is an explicit modeled
assumption. The evaluated dates are prior inspected data, not holdout.
"""
from __future__ import annotations
import argparse, json, hashlib, math
from datetime import datetime,timezone,timedelta
from pathlib import Path

META_SHA='97ff6de7870a753aa05b014af6de1e3bd609400708b5a4115c31316ee1118630'
TIER_SHA='468f6ba9b98717f647c5c442b2325bb194cee8fde03a26bd0ff45598f8a368c5'
FEE=0.0004

def read_exact(path: Path, sha: str):
    b=path.read_bytes()
    if hashlib.sha256(b).hexdigest()!=sha:raise ValueError('input SHA mismatch')
    return json.loads(b)

def funding_rows(rows, start_ms:int, stop_ms:int):
    """Validate exact native payment moments; never round or fill missing fees."""
    parsed=[]
    for r in rows:
        t=r['fundingTime'];rate=float(r['fundingRate']);mark=float(r['markPrice'])
        if type(t) is not int or not math.isfinite(rate) or not math.isfinite(mark) or mark<=0:raise ValueError('bad funding row')
        parsed.append((t,rate,mark))
    times=[r[0] for r in parsed]
    if times!=sorted(set(times)):raise ValueError('duplicate or unordered funding')
    inside=[r for r in parsed if start_ms<=r[0]<stop_ms]
    # Require adjacent published payment before/after the window, and an exact
    # fixed schedule for this bounded probe. Different schedules are held.
    before=[r for r in parsed if r[0]<start_ms];after=[r for r in parsed if r[0]>=stop_ms]
    if not inside or not before or not after:raise ValueError('funding interval not bracketed')
    bracket=[before[-1],*inside,after[0]]
    aligned=[r[0]//60_000*60_000 for r in bracket]
    if any(r[0]-a>1000 for r,a in zip(bracket,aligned,strict=True)):raise ValueError('unexpected funding timestamp offset')
    steps={b-a for a,b in zip(aligned,aligned[1:])}
    if len(steps)!=1 or next(iter(steps)) not in (4*3600000,8*3600000):raise ValueError('funding cadence gap/unsupported transition')
    return bracket,next(iter(steps))

def market_from_snapshot(pair,metadata,tiers):
    r=metadata['records'][pair]
    if r.get('symbol')!=pair or r.get('linear') is not True or r.get('swap') is not True or r.get('contractSize')!=1.0:
        raise ValueError('not exact linear unit perpetual contract')
    if pair not in tiers or not tiers[pair]:raise ValueError('missing leverage tiers')
    base=pair.split('/')[0]
    if pair!=base+'/USDT:USDT':raise ValueError('not USDT perpetual')
    # Snapshot supplies all numeric exchange precision, limits and leverage
    # tiers. Identity flags describe the already verified historical market.
    return {'id':base+'USDT','symbol':pair,'base':base,'quote':'USDT','settle':'USDT','baseId':base,'quoteId':'USDT','settleId':'USDT',
            'active':True,'type':'swap','spot':False,'margin':False,'swap':True,'future':False,'option':False,'contract':True,
            'linear':True,'inverse':False,'contractSize':r['contractSize'],'precision':r['precision'],'limits':r['limits'],
            'maker':FEE,'taker':FEE,'info':{}}

def parsed_futures_tiers(exchange,pair,tiers):
    """Use the installed native parser, exactly like fill_leverage_tiers."""
    raw=tiers[pair];parsed=[]
    for tier in raw:
        amount=tier.get('info',{}).get('cum')
        if amount is None or not math.isfinite(float(amount)) or float(amount)<0:raise ValueError('missing exact maintenance amount')
        value=exchange.parse_leverage_tier(tier)
        expected={k:tier[k] for k in ('minNotional','maxNotional','maintenanceMarginRate','maxLeverage')}
        expected['maintAmt']=float(amount)
        if value!=expected:raise ValueError('native tier projection mismatch')
        parsed.append(value)
    if not parsed or parsed[0]['minNotional']!=0:raise ValueError('unbound base leverage tier')
    return parsed

def main():
    from freqtrade.enums import RunMode,TradingMode,MarginMode
    from freqtrade.exchange.binance import Binance
    from freqtrade.optimize.backtesting import Backtesting
    from freqtrade.optimize.hyperopt.hyperopt_optimizer import HyperOptimizer
    from freqtrade.optimize.hyperopt.hyperopt import Hyperopt
    from joblib import dump
    from unittest.mock import patch
    import pandas as pd
    import ccxt
    from run_native_causal import read_input
    p=argparse.ArgumentParser();p.add_argument('--receipt',type=Path,required=True);p.add_argument('--one',type=Path,required=True)
    p.add_argument('--funding',type=Path,required=True);p.add_argument('--funding-sha',required=True);p.add_argument('--metadata',type=Path,required=True);p.add_argument('--tiers',type=Path,required=True)
    a=p.parse_args();root=Path('/fixture'); proof=json.loads(a.receipt.read_bytes());pair=proof['pair'];period=proof['period']
    if proof.get('synthetic') is not False or proof.get('actual_c11_wallet_evaluation') is not False or proof.get('native_walk_forward_windows')!=2:
        raise ValueError('not a verified real native rolling proof')
    if hashlib.sha256(a.one.read_bytes()).hexdigest()!=proof['source_sha']['1m']:raise ValueError('raw candle drift')
    metadata=read_exact(a.metadata,META_SHA);tiers=read_exact(a.tiers,TIER_SHA)
    if str(metadata['ccxt_version'])!=ccxt.__version__:raise ValueError('ccxt snapshot/runtime mismatch')
    market=market_from_snapshot(pair,metadata,tiers)
    start,stop=(datetime.strptime(x,'%Y%m%d').replace(tzinfo=timezone.utc) for x in period.split('-'))
    if stop-start!=timedelta(days=2):raise ValueError('unexpected training period')
    rates,cadence=funding_rows(read_exact(a.funding,a.funding_sha),int(start.timestamp()*1000),int(stop.timestamp()*1000))
    fund=pd.DataFrame(rates,columns=['time','funding_rate','open']);fund['date']=pd.to_datetime(fund['time'],unit='ms',utc=True)
    frame=read_input(a.one,60000);frame=frame.loc[(frame.date>=start)&(frame.date<stop)]
    model_id=proof['model_identifier'];pred_dir=root/'models'/model_id/'backtesting_predictions';pred_files=sorted(pred_dir.glob('*.feather'))
    if len(pred_files)!=2:raise ValueError('not exact rolling prediction windows')
    pred=pd.concat([pd.read_feather(x) for x in pred_files],ignore_index=True)
    data=frame.merge(pred[['date','do_predict','&-risk_return']],on='date',how='inner',validate='one_to_one').sort_values('date')
    if len(data)!=2880 or len(frame)!=2880 or len(pred)!=2880:raise ValueError('prediction/candle join incomplete')
    config={'user_data_dir':root,'strategy_path':str(root),'strategy':'C11CausalFreqAI','runmode':RunMode.BACKTEST,'trading_mode':TradingMode.FUTURES,'margin_mode':MarginMode.ISOLATED,
            'dry_run':True,'dry_run_wallet':1000,'stake_currency':'USDT','stake_amount':100,'tradable_balance_ratio':1.,'max_open_trades':1,'timeframe':'1m','timerange':period,'fee':FEE,'liquidation_buffer':.05,
            'exchange':{'name':'binance','key':'','secret':'','enable_ws':False,'pair_whitelist':[pair],'pair_blacklist':[],'ccxt_config':{},'ccxt_async_config':{},'skip_pair_validation':False},
            'pairlists':[{'method':'StaticPairList'}],'datadir':root/'actual-empty-data','dataformat_ohlcv':'json','dataformat_trades':'json',
            'entry_pricing':{'price_side':'same','use_order_book':False},'exit_pricing':{'price_side':'other','use_order_book':False},'unfilledtimeout':{'entry':10,'exit':10,'unit':'minutes'},
            'order_types':{'entry':'limit','exit':'limit','stoploss':'limit','stoploss_on_exchange':False},'order_time_in_force':{'entry':'GTC','exit':'GTC'},'backtest_cache':'none','export':'none','enable_protections':False}
    config['datadir'].mkdir(exist_ok=True)
    exchange=Binance(config,validate=False,load_leverage_tiers=False)
    try:
        exchange._markets={pair:market};exchange._api.set_markets([market]);exchange._api_async.set_markets([market]);exchange._leverage_tiers={pair:parsed_futures_tiers(exchange,pair,tiers)}
        bt=Backtesting(config,exchange=exchange);bt._set_strategy(bt.strategylist[0]);bt.strategy.prediction_threshold.value=0.0
        # Native funding calculation keeps exact millisecond payment times.
        # Call every minute and on close, so observed 4h/8h schedules aren't
        # approximated by the default exchange-wide timeframe.
        bt.funding_fee_timeframe_secs=60
        bt.futures_data={pair:exchange.combine_funding_and_mark(fund[['date','funding_rate']],fund[['date','open']])}
        baseline=bt.backtest({pair:data.copy()},data.date.iloc[0].to_pydatetime(),data.date.iloc[-1].to_pydatetime())
        count=len(baseline['results'])
        config.update(runmode=RunMode.HYPEROPT,spaces=['buy'],hyperopt_loss='ProfitDrawDownHyperOptLoss',hyperopt_min_trades=1,epochs=3,early_stop=0,verbosity=0)
        bt.strategy.ft_load_hyper_params(True);file=root/'actual-hyperopt-predictions.pkl';dump({pair:data},file)
        try:
            with patch('freqtrade.optimize.hyperopt.hyperopt_optimizer.Backtesting',return_value=bt),patch.object(HyperOptimizer,'_setup_logging_mp_workaround',return_value=None):optimizer=HyperOptimizer(config,file)
            optimizer.min_date=data.date.iloc[0].to_pydatetime();optimizer.max_date=data.date.iloc[-1].to_pydatetime();optimizer.init_spaces();study=optimizer.get_optimizer(random_state=7)
            runner=object.__new__(Hyperopt);runner.opt=study;runner.count_skipped_epochs=0;epochs=[]
            for idx in range(3):
                asked,_=runner.get_asked_points(1,optimizer.o_dimensions);assert len(asked)==1
                trial=asked[0];result=optimizer.generate_optimizer(trial.params);study.tell(trial,float(result['loss']))
                assert 'results_metrics' in result and 'total_profit' in result
                epochs.append({'epoch':idx+1,'parameters':trial.params,'metrics_present':True})
            out={'schema':'native-public-futures-hyperopt-threshold-proof-v1','pair':pair,'period':period,'native_epochs':epochs,
                 'real_public_candles':True,'funding_source_sha256':a.funding_sha,'snapshot_metadata_sha256':META_SHA,'tiers_sha256':TIER_SHA,
                 'funding_cadence_ms':cadence,'funding_rows_bracketed':len(rates),'modeled_fee':FEE,'native_baseline_trade_count':count,
                 'prediction_rows':len(data),'actual_c11_wallet_evaluation':False,'unseen_holdout':False,'net_return_claim':False}
            with (root/'native-public-futures-hyperopt-receipt.json').open('x') as f:json.dump(out,f,sort_keys=True)
            print(json.dumps(out,sort_keys=True))
        finally:file.unlink(missing_ok=True)
    finally:
        exchange.close();Backtesting.cleanup()
if __name__=='__main__':main()
