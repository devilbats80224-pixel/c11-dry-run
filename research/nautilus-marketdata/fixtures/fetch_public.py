"""Fetch only four verified Binance public archive slices; no credentials."""
import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

DAY="2026-10-01"
START=1790812800000
SIZES={"1m":60_000, "15m":900_000}
def read(url, size):
    with urlopen(url,timeout=20) as r:
        result=r.read(size+1)
    if len(result)>size:
        raise ValueError("oversize Binance archive")
    return result

def fetch():
    out={"source":"Binance public USD-M daily archives","data":{},"archives":{}}
    for symbol in ("BTCUSDT","ETHUSDT"):
        out["data"][symbol]={}
        for interval,step in SIZES.items():
            name=f"{symbol}-{interval}-{DAY}"
            url=f"https://data.binance.vision/data/futures/um/daily/klines/{symbol}/{interval}/{name}.zip"
            checksum=read(url+".CHECKSUM",512).decode().split()[0]
            raw=read(url,2_000_000)
            if hashlib.sha256(raw).hexdigest()!=checksum:
                raise ValueError("public checksum mismatch")
            with ZipFile(io.BytesIO(raw)) as z:
                rows=csv.reader(io.StringIO(z.read(name+".csv").decode()))
                chunk=[[int(r[0]),*r[1:6],int(r[6]),r[7],int(r[8]),*r[9:12]]
                       for r in rows if r[0].isdigit() and START<=int(r[0])<START+3_600_000]
            if len(chunk)*step!=3_600_000:
                raise ValueError(f"incomplete archive {symbol} {interval}")
            out["data"][symbol][interval]=chunk
            out["archives"][f"{symbol}/{interval}"]={"sha256":checksum,"url":url}
    return out

if __name__=="__main__":
    print(json.dumps(fetch(),sort_keys=True,separators=(",",":")))
