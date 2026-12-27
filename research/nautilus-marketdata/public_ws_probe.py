"""Bounded one-symbol live public WebSocket comparison; no account or execution."""
import asyncio
import json
from time import monotonic
from ccxt.pro import binanceusdm
from nautilus_trader.adapters.binance.websocket.client import BinanceWebSocketClient
from nautilus_trader.common.component import LiveClock

async def native():
    q=asyncio.Queue()
    def handler(raw):
        d=json.loads(raw)
        k=d.get("data",d).get("k",{})
        if k.get("s")=="BTCUSDT" and k.get("i")=="1m":
            q.put_nowait((monotonic(),bool(k["x"]),k["t"],k["T"]))
    c=BinanceWebSocketClient(LiveClock(),"wss://fstream.binance.com/market",handler,None,asyncio.get_running_loop())
    first=monotonic()
    try:
        await c.subscribe_bars("BTCUSDT","1m")
        t,_,_,_=await asyncio.wait_for(q.get(),9)
        print(json.dumps(dict(backend="nautilus",first_seconds=round(t-first,3))),flush=True)
        while True:
            t,closed,opened,closed_at=await asyncio.wait_for(q.get(),12)
            if closed:
                return dict(backend="nautilus",closed_open=opened,closed_at=closed_at)
    finally:
        await c.disconnect()

async def ccxt_watch():
    c=binanceusdm({"timeout":12_000,"options":{"fetchMarkets":{"types":["linear"]}}})
    start=monotonic()
    try:
        last=None
        while True:
            bars=await c.watch_ohlcv("BTC/USDT:USDT","1m",limit=3)
            latest=bars[-1][0]
            if last is None:
                print(json.dumps(dict(backend="ccxt",first_seconds=round(monotonic()-start,3))),flush=True)
            elif latest>last:
                return dict(backend="ccxt",previous_open=last,new_open=latest)
            last=latest
    finally:
        await c.close()

async def bounded(fn):
    try:
        return await asyncio.wait_for(fn(),76)
    except Exception as err:
        return dict(backend=fn.__name__,error=type(err).__name__,detail=str(err)[:300])

async def main():
    left,right=await asyncio.gather(bounded(native),bounded(ccxt_watch))
    same=left.get("closed_open") is not None and left.get("closed_open")==right.get("previous_open")
    print(json.dumps(dict(closed_boundary_match=same,nautilus=left,ccxt=right),indent=2))
    return 0 if same else 1
if __name__=="__main__":
    raise SystemExit(asyncio.run(main()))
