"""Compare separate Nautilus and CCXT public-only USD-M REST calls."""
import asyncio
import json
from time import monotonic

import ccxt.async_support
from nautilus_trader.adapters.binance.common.enums import BinanceKlineInterval
from nautilus_trader.adapters.binance.futures.http.market import BinanceFuturesMarketHttpAPI
from nautilus_trader.adapters.binance.http.client import BinanceHttpClient
from nautilus_trader.common.component import LiveClock

from replay import STEPS, normalize

async def fetch_pair(exchange, native, symbol, interval, start, stop):
    params=dict(symbol=symbol, interval=interval, limit=4, startTime=start, endTime=stop-1)
    async def one():
        t=monotonic()
        raw=await exchange.fapiPublicGetKlines(params)
        for row in raw:
            for idx in (0,6,8):
                row[idx]=int(row[idx])
        return normalize("ccxt",symbol,interval,raw),monotonic()-t
    async def two():
        t=monotonic()
        raw=await native.query_klines(symbol,BinanceKlineInterval(interval),4,start,stop-1)
        rows=[[k.open_time,k.open,k.high,k.low,k.close,k.volume,k.close_time,
               k.asset_volume,k.trades_count,k.taker_base_volume,k.taker_quote_volume,k.ignore] for k in raw]
        return normalize("nautilus",symbol,interval,rows),monotonic()-t
    (a,ta),(b,tb)=await asyncio.wait_for(asyncio.gather(one(),two()),15)
    if a!=b or [x.start for x in a]!=list(range(start,stop,STEPS[interval])):
        raise ValueError(f"Unequal or incomplete public live REST batches: {symbol} {interval}")
    return dict(symbol=symbol,interval=interval,closed_matches=len(a),
                ccxt_seconds=round(ta,3),nautilus_seconds=round(tb,3))

async def main():
    c=ccxt.async_support.binanceusdm({"timeout":10_000})
    n=BinanceFuturesMarketHttpAPI(BinanceHttpClient(LiveClock(),None,None,"https://fapi.binance.com"))
    try:
        server=int((await asyncio.wait_for(c.fapiPublicGetTime(),12))["serverTime"])
        out=[]
        for sym in ("BTCUSDT","ETHUSDT"):
            for interval,step in STEPS.items():
                stop=server//step*step
                out.append(await fetch_pair(c,n,sym,interval,stop-4*step,stop))
        print(json.dumps(out,indent=2))
    finally:
        await c.close()

if __name__=="__main__":
    asyncio.run(main())
