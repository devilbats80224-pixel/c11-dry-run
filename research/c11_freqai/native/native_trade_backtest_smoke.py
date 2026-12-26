"""Actual native Backtesting engine, synthetic SPOT metadata, no network/orders.

Uses actual saved native FreqAI synthetic predictions from prior rolling test.
Not a futures/C11 wallet parity test, no historical return claim.
"""
from pathlib import Path
import json
import pandas as pd
from freqtrade.enums import RunMode,TradingMode,MarginMode
from freqtrade.exchange.binance import Binance
from freqtrade.optimize.backtesting import Backtesting
from run_native_causal import synthetic_frames

root=Path('/fixture');pair='BTC/USDT'
# Exact synthetic market metadata; no real exchange lookup.
market={'id':'BTCUSDT','symbol':pair,'base':'BTC','quote':'USDT','baseId':'BTC','quoteId':'USDT','active':True,'type':'spot','spot':True,
        'margin':False,'swap':False,'future':False,'option':False,'contract':False,'contractSize':None,'linear':None,'inverse':None,
        'precision':{'amount':.000001,'price':.01},'limits':{'amount':{'min':.000001,'max':100000},'price':{'min':.01,'max':1000000},'cost':{'min':1,'max':1000000}},'maker':.0004,'taker':.0004,'info':{}}
(root/'synthetic-data').mkdir(exist_ok=True)
config={'user_data_dir':root,'strategy_path':str(root),'strategy':'C11CausalFreqAI','runmode':RunMode.BACKTEST,'trading_mode':TradingMode.SPOT,'margin_mode':MarginMode.NONE,
        'dry_run':True,'dry_run_wallet':1000,'stake_currency':'USDT','stake_amount':100,'tradable_balance_ratio':1.,'max_open_trades':1,'timeframe':'1m','timerange':'20240103-20240105','fee':.0004,
        'exchange':{'name':'binance','key':'','secret':'','enable_ws':False,'pair_whitelist':[pair],'pair_blacklist':[],'ccxt_config':{},'ccxt_async_config':{},'skip_pair_validation':False},
        'pairlists':[{'method':'StaticPairList'}],'datadir':root/'synthetic-data','dataformat_ohlcv':'json','dataformat_trades':'json',
        'entry_pricing':{'price_side':'same','use_order_book':False},'exit_pricing':{'price_side':'other','use_order_book':False},'unfilledtimeout':{'entry':10,'exit':10,'unit':'minutes'},
        'order_types':{'entry':'limit','exit':'limit','stoploss':'limit','stoploss_on_exchange':False},'order_time_in_force':{'entry':'GTC','exit':'GTC'},'backtest_cache':'none','export':'none','enable_protections':False}
# Native Exchange constructor, validation false prevents remote market load;
# explicitly set synthetic metadata on native ccxt client and Freqtrade cache.
exchange=Binance(config,validate=False,load_leverage_tiers=False)
try:
    exchange._markets={pair:market}
    exchange._api.set_markets([market]);exchange._api_async.set_markets([market])
    bt=Backtesting(config,exchange=exchange)
    bt._set_strategy(bt.strategylist[0]); bt.strategy.prediction_threshold.value=0.0
    frame=synthetic_frames()['1m']; pred_dir=root/'models'/'c11-causal-synthetic-v1'/'backtesting_predictions'
    predicted=pd.concat([pd.read_feather(p) for p in sorted(pred_dir.glob('*.feather'))],ignore_index=True)
    data=frame.merge(predicted[['date','do_predict','&-risk_return']],on='date',how='inner')
    assert len(data)==2880
    result=bt.backtest({pair:data.copy()},data.date.iloc[0].to_pydatetime(),data.date.iloc[-1].to_pydatetime())
    count=len(result['results']);assert count>0,count
    receipt={'schema':'native-freqtrade-synthetic-trade-engine-v1','synthetic_spot_market':True,'native_backtest_trades':count,
             'source_native_freqai_predictions':len(data),'actual_market_or_c11_parity':False,'net_return_claim':False,'live_orders':0}
    print(json.dumps(receipt,sort_keys=True));(root/'native-trade-engine-receipt.json').write_text(json.dumps(receipt,sort_keys=True)+'\n')
    # Actual Freqtrade native HyperOptimizer.generate_optimizer evaluates a
    # fixed, already-generated prediction frame. Only decision threshold is
    # optimized; the FreqAI model/features remain unchanged. Single process;
    # no worker pool/manager is needed for these three controlled epochs.
    import sys
    if '--hyperopt' in sys.argv:
        from unittest.mock import patch
        from joblib import dump
        from freqtrade.optimize.hyperopt.hyperopt_optimizer import HyperOptimizer
        from freqtrade.optimize.hyperopt.hyperopt import Hyperopt
        config.update(runmode=RunMode.HYPEROPT,spaces=['buy'],hyperopt_loss='ProfitDrawDownHyperOptLoss',hyperopt_min_trades=1,epochs=3,early_stop=0,verbosity=0)
        bt.strategy.ft_load_hyper_params(True)
        file=root/'synthetic-hyperopt-predictions.pkl';dump({pair:data},file)
        try:
            with patch('freqtrade.optimize.hyperopt.hyperopt_optimizer.Backtesting',return_value=bt),patch.object(HyperOptimizer,'_setup_logging_mp_workaround',return_value=None):
                optimizer=HyperOptimizer(config,file)
            optimizer.min_date=data.date.iloc[0].to_pydatetime();optimizer.max_date=data.date.iloc[-1].to_pydatetime()
            optimizer.init_spaces(); study=optimizer.get_optimizer(random_state=7)
            runner=object.__new__(Hyperopt);runner.opt=study;runner.count_skipped_epochs=0
            results=[]
            for epoch in range(3):
                asked,_=runner.get_asked_points(1,optimizer.o_dimensions)
                assert len(asked)==1
                trial=asked[0];result=optimizer.generate_optimizer(trial.params)
                study.tell(trial,float(result['loss']))
                results.append(result)
            assert len(results)==3 and all('results_metrics' in r and 'total_profit' in r for r in results)
            proof={'schema':'native-freqtrade-synthetic-hyperopt-epoch-v1','native_trade_backtest_epochs':len(results),'optimized_parameters':['prediction_threshold'],'native_loss':type(optimizer.custom_hyperoptloss).__name__,'unchanged_freqai_predictions':len(data),'synthetic_only':True,'actual_market_or_c11_parity':False,'net_return_claim':False}
            print(json.dumps(proof,sort_keys=True));(root/'native-hyperopt-epochs-receipt.json').write_text(json.dumps(proof,sort_keys=True)+'\n')
        finally:file.unlink()
finally:
    exchange.close();Backtesting.cleanup()
