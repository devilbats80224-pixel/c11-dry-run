"""Isolated smoke: close both public subscribers across the same real minute."""
import asyncio
from datetime import datetime,timezone
import json
from time import monotonic
from urllib.parse import urlencode
from urllib.request import urlopen

from public_ws_probe import native, ccxt_watch, bounded
from replay import normalize, MINUTE

ROOT="https://fapi.binance.com"
def public(path,params):
    with urlopen(ROOT+path+"?"+urlencode(params),timeout=8) as r:
        return json.load(r)

async def trial():
    a,b=await asyncio.gather(bounded(native),bounded(ccxt_watch))
    previous=a.get("closed_open")
    assert previous is not None and previous==b.get("previous_open"), (a,b)
    missed=previous+MINUTE
    await asyncio.sleep(max(0,(missed+MINUTE+1500-public("/fapi/v1/time",{})["serverTime"])/1000))
    started=monotonic()
    tasks=[asyncio.create_task(bounded(fn)) for fn in (native,ccxt_watch)]
    raw=await asyncio.to_thread(public,"/fapi/v1/klines",dict(symbol="BTCUSDT",interval="1m",startTime=missed,endTime=missed+MINUTE-1,limit=1))
    left=normalize("ccxt","BTCUSDT","1m",raw)
    right=normalize("nautilus","BTCUSDT","1m",raw)
    assert left==right and len(left)==1 and left[0].start==missed
    print(json.dumps(dict(missed_open_utc=datetime.fromtimestamp(missed/1000,timezone.utc).isoformat(),
                          shared_rest_seconds=round(monotonic()-started,3),recovered_exact_match=True)),flush=True)
    a,b=await asyncio.gather(*tasks)
    assert a.get("closed_open")==b.get("previous_open") and a.get("closed_open",0)>missed, (a,b)
    print(json.dumps(dict(result="BOTH_RECONNECTED_AND_OBSERVED_SAME_NEW_CLOSE",
                          native=a,ccxt=b)),flush=True)
asyncio.run(trial())
