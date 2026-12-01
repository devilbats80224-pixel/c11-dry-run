"""Archive validated closed public minutes without creating strategy authority."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from capture import digest, sanitize
from causal_bars import ClosedBar,MINUTE,QUARTER
from native_minute_clock import admitted_closed_clock
from no_sqlite_busy import optional_observation


@dataclass(frozen=True)
class ArchivedMinuteInput:
    raw:tuple
    arrived_ms:int
    received_ms:int  # the safe as-of clock: observed by the protected owner
    source_proof:str


def _raw(record,pair,symbol,end,generation,expires,observed):
    payload=dict(record)
    pin=payload.pop('row_sha256')
    if (not re.fullmatch('[a-f0-9]{64}',pin) or digest(payload)!=pin
            or (record['capture_grade'],record['reported_http'],record['symbol'],record['timeframe'],
                record['end_ms'],record['generation'])!=('VALIDATED_ROWS',200,symbol,'1m',end,generation)
            or pair!=symbol[:-4]+'/USDT:USDT'):
        return None
    source=record['source']
    want=dict(symbol=symbol,interval='1m',startTime=str(end-record['limit']*MINUTE),
              endTime=str(end-1),limit=str(record['limit']))
    if ((source['method'],source['scheme'],source['host'],source['path'],source['status'])!=
            ('GET','https','fapi.binance.com','/fapi/v1/klines',200)
            or source['initial_request_uses_tls_verification'] is not True
            or source['request_query']!=want
            or not end<=record['queued_at_ms']<=record['request_ms']<=source['request_time_ms']<=
                source['response_time_ms']<=record['receive_ms']<=observed<expires
            or observed>=record['deadline_exclusive_ms']):
        return None
    seen=record['receive_ms']
    raw=tuple(map(tuple,sanitize(record['raw_kline_rows'],'1m',end,record['limit'],record['request_ms'])))
    if not admitted_closed_clock(end,expires,record['request_ms'],seen,observed,raw):
        return None
    return ArchivedMinuteInput(raw,seen,observed,pin)


def load_renewed_source(store,scope,now,authority):
    """Observe only. Separate from any request, candle, or strategy authority."""
    if store.db.in_transaction or not scope.end<=now<scope.expires or authority() is not True:
        return None

    def read():
        if not store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                               "AND name='native_closed_minute_capture'").fetchone():
            return None
        row=store.db.execute(
            'SELECT c.generation,c.arrived,c.observed,c.source_pin,c.rows_pin,c.payload,p.expires,p.capture '
            'FROM native_closed_minute_custody c JOIN native_closed_minute_capture p '
            'ON c.symbol=p.symbol AND c.boundary=p.boundary '
            'WHERE p.pair=? AND c.symbol=? AND c.boundary=?',
            (scope.pair,scope.symbol,scope.end)).fetchone()
        if row is None:return None
        generation,arrived,observed,pin,rows_pin,payload,expires,capture=row
        if not generation<scope.generation or not scope.end<=arrived<=observed<expires<=now:
            return None
        try:
            result=_raw(json.loads(capture),scope.pair,scope.symbol,scope.end,generation,expires,observed)
            if (result is None or result.arrived_ms!=arrived or result.source_proof!=pin
                    or sha256(payload.encode()).hexdigest()!=rows_pin
                    or payload!=_observations(result.raw,scope.end)):
                return None
        except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError):
            return None
        return result if authority() is True else None
    return optional_observation(read,(store.db,))


def _observations(raw,end):
    rows=tuple((r[0],*(float(r[i]) for i in (1,2,3,4,5,7))) for r in raw if r[0]>=end-QUARTER)
    return json.dumps(rows,separators=(',',':'),allow_nan=False)


def retain(store,proof,scope,authority,wall,*,capture):
    now=wall()
    if store.db.in_transaction:
        return False
    if (proof.ticket.scope is not scope or proof.ticket.lane!='1m' or
            not re.fullmatch('[a-f0-9]{64}',proof.source_proof) or
            not admitted_closed_clock(scope.end,scope.expires,proof.ticket.request_ms,proof.received_ms,now,proof.raw)):
        return False
    # Preserve only this closing quarter. Keep exchange-arrival evidence
    # distinct from the later owner-visible persistence timestamp.
    terminal=tuple(r for r in proof.raw if r[0]>=scope.end-QUARTER)
    if tuple(r[0] for r in terminal)!=tuple(range(scope.end-QUARTER,scope.end,MINUTE)):
        return False
    observations=tuple((r[0],*(float(r[i]) for i in (1,2,3,4,5,7))) for r in terminal)
    if not all(ClosedBar(t,now,*values).valid(MINUTE) for t,*values in observations):
        return False
    try:
        archived=_raw(capture,scope.pair,scope.symbol,scope.end,scope.generation,scope.expires,now)
        if (archived is None or archived.raw!=proof.raw or archived.arrived_ms!=proof.received_ms
                or archived.source_proof!=proof.source_proof):
            return False
        body=json.dumps(capture,sort_keys=True,separators=(',',':'),allow_nan=False)
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError):
        return False
    blob=_observations(proof.raw,scope.end)
    pin=sha256(blob.encode()).hexdigest()
    def persist():
        if not authority():
            return False
        with store.db:
            store.db.execute('BEGIN IMMEDIATE')
            store.db.execute('CREATE TABLE IF NOT EXISTS native_closed_minute_custody ('
                'symbol TEXT NOT NULL, boundary INTEGER NOT NULL, generation INTEGER NOT NULL, '
                'arrived INTEGER NOT NULL, observed INTEGER NOT NULL, source_pin TEXT NOT NULL, '
                'rows_pin TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(symbol,boundary))')
            store.db.execute('CREATE TABLE IF NOT EXISTS native_closed_minute_capture ('
                'symbol TEXT NOT NULL, boundary INTEGER NOT NULL, pair TEXT NOT NULL, '
                'expires INTEGER NOT NULL, capture TEXT NOT NULL, PRIMARY KEY(symbol,boundary))')
            current=store.db.execute('SELECT rows_pin FROM native_closed_minute_custody WHERE symbol=? AND boundary=?',
                                     (scope.symbol,scope.end)).fetchone()
            if current is not None:
                return current[0]==pin and authority()
            store.db.execute('INSERT INTO native_closed_minute_custody VALUES (?,?,?,?,?,?,?,?)',
                             (scope.symbol,scope.end,scope.generation,proof.received_ms,now,proof.source_proof,pin,blob))
            store.db.execute('INSERT INTO native_closed_minute_capture VALUES (?,?,?,?,?)',
                             (scope.symbol,scope.end,scope.pair,scope.expires,body))
            if not authority():
                store.db.rollback()
                return False
        return True
    return optional_observation(persist,(store.db,)) is True
