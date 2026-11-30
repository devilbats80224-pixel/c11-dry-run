"""Archive validated closed public minutes without creating strategy authority."""
from hashlib import sha256
import json
import re

from causal_bars import ClosedBar,MINUTE,QUARTER
from native_minute_clock import admitted_closed_clock
from no_sqlite_busy import optional_observation


def retain(store,proof,scope,authority,wall):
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
    blob=json.dumps(observations,separators=(',',':'),allow_nan=False)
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
            current=store.db.execute('SELECT rows_pin FROM native_closed_minute_custody WHERE symbol=? AND boundary=?',
                                     (scope.symbol,scope.end)).fetchone()
            if current is not None:
                return current[0]==pin and authority()
            store.db.execute('INSERT INTO native_closed_minute_custody VALUES (?,?,?,?,?,?,?,?)',
                             (scope.symbol,scope.end,scope.generation,proof.received_ms,now,proof.source_proof,pin,blob))
            if not authority():
                store.db.rollback()
                return False
        return True
    return optional_observation(persist,(store.db,)) is True
