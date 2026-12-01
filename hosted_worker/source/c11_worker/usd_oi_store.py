"""Shared USD OI evidence schema for both installed observer stores."""
from hashlib import sha256
import json
import re

from closed_oi_value import FIVE, OiFact, decode_binance_oi_value
from exact_symbol import ID_CHAR

USD_OI_SOURCE = 'binance-usdm-openInterestHist-5m-sumOpenInterestValue'
USD_OI_SYMBOL = re.compile(fr'{ID_CHAR}{{2,40}}')


def digest(value):
    raw=json.dumps(value,sort_keys=True,separators=(',', ':'),allow_nan=False)
    return sha256(raw.encode()).hexdigest()


class UsdOiStore:
    def _install_usd_oi(self):
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS usd_oi_page (
                digest TEXT PRIMARY KEY, symbol TEXT NOT NULL, from_ms INTEGER NOT NULL,
                through_ms INTEGER NOT NULL, requested_ms INTEGER NOT NULL,
                seen_ms INTEGER NOT NULL, body BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS usd_oi_observation (
                page_digest TEXT NOT NULL, symbol TEXT NOT NULL, period_end_ms INTEGER NOT NULL,
                seen_ms INTEGER NOT NULL, usd_value TEXT NOT NULL,
                PRIMARY KEY(page_digest,period_end_ms)
            );
            CREATE INDEX IF NOT EXISTS usd_oi_asof_idx
                ON usd_oi_observation(symbol,period_end_ms,seen_ms);
        """)

    def record_usd_oi(self,symbol,start,end,requested,seen,body):
        """Persist the original response and actual receipt time, never a rank lease."""
        if (type(requested) is not int or type(seen) is not int or not 0 < requested <= seen
                or type(symbol) is not str or not USD_OI_SYMBOL.fullmatch(symbol)):
            raise ValueError('C11_USD_OI_REQUEST_CLOCK_OR_SYMBOL')
        facts=decode_binance_oi_value(symbol,start,end,seen,body)
        key=digest((USD_OI_SOURCE,symbol,start,end,requested,seen,sha256(body).hexdigest()))
        with self.transaction():
            self.bind(USD_OI_SOURCE,{'host':'fapi.binance.com','path':'/futures/data/openInterestHist',
                                     'period':'5m','field':'sumOpenInterestValue'})
            added=self.db.execute('INSERT OR IGNORE INTO usd_oi_page VALUES (?,?,?,?,?,?,?)',
                                  (key,symbol,start,end,requested,seen,body)).rowcount
            if not added:
                return False
            self.db.executemany('INSERT INTO usd_oi_observation VALUES (?,?,?,?,?)',
                [(key,x.symbol,x.period_end,x.seen_at,x.value) for x in facts])
        return True

    def usd_oi_as_of(self,symbol,start,end,as_of):
        if (type(symbol) is not str or not USD_OI_SYMBOL.fullmatch(symbol) or not symbol.endswith('USDT')
                or any(type(x) is not int for x in (start,end,as_of))
                or not 0 < start <= end or start%FIVE or end%FIVE or end-start >= 500*FIVE):
            raise ValueError('C11_USD_OI_READER_SCOPE')
        rows=self.db.execute('SELECT symbol,period_end_ms,seen_ms,usd_value FROM usd_oi_observation '
            'WHERE symbol=? AND period_end_ms BETWEEN ? AND ? AND seen_ms<=? '
            'ORDER BY period_end_ms,seen_ms,page_digest',(symbol,start,end,as_of))
        return tuple(OiFact(*r) for r in rows)
