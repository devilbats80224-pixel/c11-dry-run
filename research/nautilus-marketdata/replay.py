"""Offline public-market-data experiment. Deliberately has no execution client."""
from dataclasses import dataclass, replace
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
import argparse
import json

import ccxt
from nautilus_trader.adapters.binance.common.schemas.market import BinanceKline
from nautilus_trader.model.data import BarType

MINUTE=60_000
STEPS={"1m":MINUTE,"5m":5*MINUTE,"15m":15*MINUTE}
CCXT=ccxt.binanceusdm()

@dataclass(frozen=True)
class Candle:
    start: int
    close_time: int
    o: Decimal
    h: Decimal
    l: Decimal
    c: Decimal
    volume: Decimal
    quote_volume: Decimal
    trades: int

@lru_cache
def bar_type(symbol, interval):
    return BarType.from_str(f"{symbol}-PERP.BINANCE-{STEPS[interval]//MINUTE}-MINUTE-LAST-EXTERNAL")

def normalize(backend,symbol,interval,rows):
    if backend not in ("nautilus","ccxt"):
        raise ValueError("unknown backend")
    step=STEPS[interval]
    candles=[]
    for row in rows:
        if len(row)!=12 or int(row[0])%step or int(row[6])!=int(row[0])+step-1:
            raise ValueError("Binance candle boundary mismatch")
        if backend=="ccxt":
            stamp,*ohlcv=CCXT.parse_ohlcv(row)
            values=tuple(Decimal(str(v)) for v in ohlcv)
            close_time=int(row[6])
            quote,trades=Decimal(row[7]),row[8]
        else:
            b=BinanceKline(*row).parse_to_binance_bar(bar_type(symbol,interval))
            values=tuple(v.as_decimal() for v in (b.open,b.high,b.low,b.close,b.volume))
            close_time=b.ts_event//1_000_000
            stamp=close_time-step+1
            quote,trades=b.quote_volume,b.count
        o,h,l,c,v=values
        if not all(n.is_finite() for n in (*values,quote)) or not (0<l<=min(o,c)<=max(o,c)<=h) or min(v,quote,trades)<0:
            raise ValueError("invalid closed candle")
        candles.append(Candle(stamp,close_time,*values,quote,trades))
    return candles

def roll(rows):
    return Candle(rows[0].start,rows[-1].close_time,rows[0].o,max(r.h for r in rows),
                  min(r.l for r in rows),rows[-1].c,sum(r.volume for r in rows),
                  sum(r.quote_volume for r in rows),sum(r.trades for r in rows))

class Handoff:
    """Research-only shared controls: provider won't decide whether to trade."""
    def __init__(self):
        self.bars={}
        self.delivered={}
        self.roster=set()
        self.generation=-1

    def rotate(self,gen,roster):
        if gen<=self.generation:
            raise ValueError("candidate generation must advance")
        self.generation=gen
        self.roster=set(roster)

    def put(self,symbol,candles):
        for row in candles:
            key=(symbol,row.start)
            if key in self.bars and self.bars[key]!=row:
                raise ValueError("conflicting closed 1m fixtures")
            self.bars[key]=row

    def missing(self,symbol,start):
        return tuple(t for t in range(start,start+STEPS["15m"],MINUTE) if (symbol,t) not in self.bars)

    def emit(self,symbol,start,direct=None):
        k=(symbol,start)
        if symbol not in self.roster or k in self.delivered:
            return None
        gaps=self.missing(symbol,start)
        if not gaps:
            chosen=roll([self.bars[symbol,t] for t in range(start,start+STEPS["15m"],MINUTE)])
            path="1m_composite"
        elif direct and direct.start==start and direct.close_time==start+STEPS["15m"]-1:
            chosen,path=direct,"direct_15m"
        else:
            return None
        self.delivered[k]=path
        return chosen

def replay(backend,tape,start,gap_count):
    if not 1<=gap_count<=14:
        raise ValueError("scenario gap count outside one candle")
    handoff=Handoff()
    syms=sorted(tape)
    handoff.rotate(0,syms)
    needed={}
    diff=False
    for idx,s in enumerate(syms):
        mins=normalize(backend,s,"1m",tape[s]["1m"])
        direct=normalize(backend,s,"15m",tape[s]["15m"])
        if any(roll(mins[i:i+15])!=d for i,d in zip(range(0,len(mins),15),direct,strict=True)):
            raise AssertionError(f"{backend} {s}: archive 1m aggregate != public 15m")
        # First close: archive presents a variable-size interrupted stream.
        handoff.put(s,mins[gap_count:15])
        # Rollover consumes verified bars independently of who originally fetched them.
        handoff.rotate(idx+1,syms)
        missing=handoff.missing(s,start)
        needed[s]=len(missing)
        pack={r.start:r for r in mins}
        handoff.put(s,[pack[k] for k in reversed(missing)])
        handoff.put(s,[pack[missing[-1]]])
        assert handoff.emit(s,start)==direct[0]
        assert handoff.emit(s,start) is None

        mid=start+STEPS["15m"]
        handoff.put(s,mins[15:29] if idx==0 else mins[15:30])
        if idx==0:
            assert handoff.emit(s,mid) is None
            # Explicit test mutation only, preserving OHLC validity: raw archive is not edited.
            d=direct[1]
            new_close=d.c+Decimal("0.01")
            alternate=replace(d,c=new_close,h=max(d.h,new_close))
            assert handoff.emit(s,mid,alternate)==alternate
            diff=alternate.c!=d.c
            handoff.put(s,mins[29:30])
            assert handoff.emit(s,mid) is None
        else:
            assert handoff.emit(s,mid)==direct[1]
        handoff.put(s,mins[30:])
        for d in direct[2:]:
            assert handoff.emit(s,d.start)==d
    return {"needed_by_symbol":needed,
            "submitted_by_symbol":{s:sum(p==s for p,_ in handoff.delivered) for s in syms},
            "fallback_bars":sum(p=="direct_15m" for p in handoff.delivered.values()),
            "duplicate_submissions":len(handoff.delivered)-len(set(handoff.delivered)),
            "fallback_price_differs_and_still_delivered":diff,
            "unresolved_gaps":sum(len(handoff.missing(s,t)) for s in syms
                                  for t in range(start,start+60*MINUTE,15*MINUTE))}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fixture",type=Path,default=Path("fixtures/binance-public.json"))
    a=p.parse_args()
    tape=json.loads(a.fixture.read_text())["data"]
    start=int(next(iter(tape.values()))["1m"][0][0])
    out={b:{str(n):replay(b,tape,start,n) for n in (1,4,11)} for b in ("ccxt","nautilus")}
    assert out["ccxt"]==out["nautilus"]
    print(json.dumps(out,indent=2,sort_keys=True))

if __name__=="__main__":
    main()
