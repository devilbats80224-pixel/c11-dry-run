"""Paired public data fault trial. No account access, strategy or orders."""
import asyncio
from dataclasses import asdict
from decimal import Decimal
import json
import time

from ccxt.pro import binanceusdm
from nautilus_trader.adapters.binance.common.enums import BinanceKlineInterval
from nautilus_trader.adapters.binance.futures.http.market import BinanceFuturesMarketHttpAPI
from nautilus_trader.adapters.binance.http.client import BinanceHttpClient
from nautilus_trader.adapters.binance.websocket.client import BinanceWebSocketClient
from nautilus_trader.common.component import LiveClock

from replay import MINUTE, normalize

SYMBOLS = ("BTCUSDT", "ETHUSDT")


def final_wire(payload):
    k = payload.get("data", payload).get("k", {})
    if k.get("x") is not True or k.get("i") != "1m" or k.get("s") not in SYMBOLS:
        return None
    return k["s"], [k["t"], k["o"], k["h"], k["l"], k["c"], k["v"], k["T"], k["q"],
                    k["n"], k["V"], k["Q"], k["B"]]


class Book:
    def __init__(self):
        self.rows = {}
        self.duplicates = 0
        self.conflicts = 0

    def put(self, provider, sym, raw, path):
        c, = normalize(provider, sym, "1m", [raw])
        key = provider, sym, c.start
        if key in self.rows:
            self.duplicates += 1
            self.conflicts += self.rows[key][0] != c
            return False
        self.rows[key] = c, time.time_ns() // 1_000_000, path
        return True


def serial(v):
    if isinstance(v, Decimal):
        return str(v)
    raise TypeError(type(v).__name__)


def log(**fields):
    print(json.dumps(fields, default=serial, sort_keys=True), flush=True)


class CcxtCapture(binanceusdm):
    def __init__(self, handler):
        super().__init__({"timeout": 10000, "options": {"fetchMarkets": {"types": ["linear"]}}})
        self.capture = handler

    def handle_ohlcv(self, client, message):
        super().handle_ohlcv(client, message)
        self.capture(message)


async def live(book, stop):
    def handler(provider, message):
        item = final_wire(message)
        if item is not None:
            symbol, row = item
            book.put(provider, symbol, row, "ws")

    native = BinanceWebSocketClient(
        LiveClock(), "wss://fstream.binance.com/market",
        lambda msg: handler("nautilus", json.loads(msg)), None, asyncio.get_running_loop())
    ccxt = CcxtCapture(lambda msg: handler("ccxt", msg))

    async def watch(symbol):
        ticker = symbol.removesuffix("USDT")
        while True:
            await ccxt.watch_ohlcv(f"{ticker}/USDT:USDT", "1m", limit=3)

    tasks = [asyncio.create_task(watch(s)) for s in SYMBOLS]
    try:
        for s in SYMBOLS:
            await asyncio.wait_for(native.subscribe_bars(s, "1m"), 10)
        await asyncio.sleep(max(0, stop - time.time()))
        for t in tasks:
            if t.done():
                t.result()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(native.disconnect(), ccxt.close())


async def heal(book, ccxt, native, missed):
    async def lookup(provider, sym):
        started = time.monotonic()
        if provider == "ccxt":
            raw = await ccxt.fapiPublicGetKlines(dict(symbol=sym, interval="1m", startTime=missed,
                                                     endTime=missed + MINUTE - 1, limit=1))
            rows = [[int(r[0]), *r[1:6], int(r[6]), r[7], int(r[8]), *r[9:]] for r in raw]
        else:
            raw = await native.query_klines(sym, BinanceKlineInterval("1m"), 1, missed, missed + MINUTE - 1)
            rows = [[k.open_time, k.open, k.high, k.low, k.close, k.volume, k.close_time,
                     k.asset_volume, k.trades_count, k.taker_base_volume, k.taker_quote_volume,
                     k.ignore] for k in raw]
        if [r[0] for r in rows] != [missed]:
            raise ValueError(f"{provider}/{sym}: expected one exact missing candle")
        book.put(provider, sym, rows[0], "rest")
        log(event="recovered", provider=provider, symbol=sym, opened_ms=missed,
            lookup_ms=round((time.monotonic()-started)*1000, 1))
    await asyncio.wait_for(asyncio.gather(*(lookup(p, s) for p in ("ccxt", "nautilus") for s in SYMBOLS)), 15)


async def main():
    # Run from a little before one scheduled boundary, skipping one whole close
    # twice. Each leg is disconnected and reconnected on the same wall timeline.
    ccxt = binanceusdm({"timeout": 10000})
    native = BinanceFuturesMarketHttpAPI(BinanceHttpClient(LiveClock(), None, None, "https://fapi.binance.com"))
    book = Book()
    try:
        server = int((await asyncio.wait_for(ccxt.fapiPublicGetTime(), 12))["serverTime"])
        skew = time.time() - server / 1000
        first_end = (server // MINUTE + (2 if server % MINUTE > 42_000 else 1)) * MINUTE
        ends = list(range(first_end, first_end + 5*MINUTE, MINUTE))
        log(event="scheduled", symbols=SYMBOLS, expected_close_ms=ends,
            forced_outage_close_ms=[ends[1], ends[3]])
        await live(book, (ends[1] - 7000) / 1000 + skew)
        for i in (1, 3):
            await asyncio.sleep(max(0, (ends[i]+1500)/1000 + skew - time.time()))
            await asyncio.gather(heal(book, ccxt, native, ends[i]-MINUTE),
                                 live(book, ((ends[i+2]-7000) if i==1 else (ends[i+1]+3500))/1000+skew))
        missing = []
        discrepancies = []
        waits = {"ccxt": [], "nautilus": []}
        for i, end in enumerate(ends):
            path = "rest" if i in (1, 3) else "ws"
            for sym in SYMBOLS:
                pair = []
                for p in waits:
                    rec = book.rows.get((p, sym, end-MINUTE))
                    if rec is None or rec[2] != path:
                        missing.append([p, sym, end, path])
                        continue
                    row, seen, actual_path = rec
                    pair.append(row)
                    waits[p].append({"symbol":sym,"path":actual_path,
                                     "ms_after_close":round(seen-end-skew*1000)})
                    log(event="bar", provider=p, symbol=sym, end=end,
                        path=actual_path, received_ms=seen, candle=asdict(row))
                if len(pair)==2 and pair[0]!=pair[1]:
                    discrepancies.append([sym,end])
        log(event="summary", paired_expected=10, missing=missing, mismatched=discrepancies,
            duplicate_deliveries_ignored=book.duplicates, conflicting_payloads=book.conflicts, latency=waits)
        return int(bool(missing or discrepancies or book.conflicts))
    finally:
        await ccxt.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
