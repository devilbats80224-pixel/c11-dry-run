"""Durable read-as-of ATR/ER state and closed-clock samples."""
from dataclasses import astuple
from hashlib import sha256
import json

from atr_er_state import advance, new_atr
from bridge_protocol import need
from causal_bars import ClosedBar, FIVE, QUARTER

VERSION = 'c11-atr20-er20-ema5-v1'
PAGE = 499


class AtrErCheckpoint:
    def __init__(self, store):
        self.store=store
        self.db=store.db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS atr_er_checkpoint (
                symbol TEXT NOT NULL, width INTEGER NOT NULL, version TEXT NOT NULL,
                origin INTEGER NOT NULL, proven INTEGER NOT NULL, observed INTEGER NOT NULL,
                next_open INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(symbol,width)
            );
            CREATE TABLE IF NOT EXISTS atr_er_quarter_anchor (
                symbol TEXT NOT NULL, width INTEGER NOT NULL, origin INTEGER NOT NULL,
                proven INTEGER NOT NULL, clock INTEGER NOT NULL, observed INTEGER NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY(symbol,width,origin,clock)
            );
            CREATE TABLE IF NOT EXISTS atr_er_selected_sample (
                symbol TEXT NOT NULL, width INTEGER NOT NULL, clock INTEGER NOT NULL,
                observed INTEGER NOT NULL, known INTEGER NOT NULL, consecutive INTEGER NOT NULL,
                atr REAL, multiplier REAL NOT NULL, signed REAL NOT NULL, basis_pin TEXT NOT NULL,
                PRIMARY KEY(symbol,width,clock)
            );
            CREATE TABLE IF NOT EXISTS atr_er_sample (
                symbol TEXT NOT NULL, width INTEGER NOT NULL, clock INTEGER NOT NULL,
                observed INTEGER NOT NULL, known INTEGER NOT NULL, consecutive INTEGER NOT NULL,
                atr REAL, multiplier REAL NOT NULL, signed REAL NOT NULL, PRIMARY KEY(symbol,width,clock)
            );
        """)

    def _state(self,symbol,width,proof):
        saved=self.db.execute('SELECT version,origin,proven,observed,next_open,payload FROM atr_er_checkpoint '
                              'WHERE symbol=? AND width=?',(symbol,width)).fetchone()
        if saved is None:
            return proof.open_ms,proof.proven_at_ms,new_atr()
        version,origin,proven,observed,next_open,payload=saved
        need((version,origin,proven)==(VERSION,proof.open_ms,proof.proven_at_ms),'C11_ATR_ER_SEED_BINDING')
        state=json.loads(payload)
        need(state['clock']==next_open and next_open==origin+state['n']*width and observed>=proven,
             'C11_ATR_ER_CHECKPOINT_CLOCK')
        return next_open,observed,state

    def cursor(self,symbol,width,proof):
        return self._state(symbol,width,proof)[0]

    def extend(self,symbol,width,proof,target,as_of,*,authority=None):
        need(width in (FIVE,QUARTER) and proof.symbol==symbol and proof.open_ms%width==target%width==0
             and proof.open_ms<=target<=as_of and proof.proven_at_ms<=as_of, 'C11_ATR_ER_SCOPE')
        need(authority is None or authority() is True, 'C11_ATR_PREP_AUTHORITY')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            need(authority is None or authority() is True, 'C11_ATR_PREP_AUTHORITY')
            start,observed,state=self._state(symbol,width,proof)
            if start>=target or observed>as_of:
                return start
            next_open=start
            pending=[]
            raw=self.db.execute(
                'SELECT open_ms,received_ms,op,high,low,close,volume,quote FROM candle '
                'WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<? AND received_ms<=? '
                'ORDER BY open_ms LIMIT ?', (symbol,width,start,target,as_of,PAGE),
            )
            for row in raw:
                bar=ClosedBar(*row)
                if bar.open_ms!=next_open:
                    break
                need(bar.valid(width),'C11_ATR_ER_CANDLE')
                if bar.open_ms%QUARTER==0 and bar.open_ms>=target-QUARTER:
                    self.db.execute('INSERT OR IGNORE INTO atr_er_quarter_anchor VALUES (?,?,?,?,?,?,?)',
                       (symbol,width,proof.open_ms,proof.proven_at_ms,bar.open_ms,observed,
                        json.dumps(state,allow_nan=False,sort_keys=True)))
                out=advance(state,bar,width)
                next_open=bar.open_ms+width
                observed=max(observed,bar.received_ms)
                pending.append((symbol,width,next_open,observed,int(out['known']),
                                out['consecutive_bars'],out['atr'],out['multiplier'],out['signed']))
            if pending:
                self.db.executemany('INSERT INTO atr_er_sample VALUES (?,?,?,?,?,?,?,?,?)',pending)
                self.db.execute('INSERT INTO atr_er_checkpoint VALUES (?,?,?,?,?,?,?,?) '
                                'ON CONFLICT(symbol,width) DO UPDATE SET observed=excluded.observed,'
                                'next_open=excluded.next_open,payload=excluded.payload',
                                (symbol,width,VERSION,proof.open_ms,proof.proven_at_ms,observed,next_open,
                                 json.dumps(state,allow_nan=False,sort_keys=True)))
                need(authority is None or authority() is True, 'C11_ATR_PREP_AUTHORITY')
            return next_open

    def _project_selected_tail(self,symbol,width,proof,end,as_of,rows):
        start=end-QUARTER
        need(width in (FIVE,QUARTER) and proof.symbol==symbol and proof.proven_at_ms<=as_of
             and end%QUARTER==0 and end<=as_of
             and tuple(r.open_ms for r in rows)==tuple(range(start,end,width))
             and all(type(r) is ClosedBar and r.valid(width) and r.received_ms<=as_of for r in rows),
             'C11_ATR_ER_SCOPE')
        cursor,observed,state=self._state(symbol,width,proof)
        if cursor<start or cursor>end or observed>as_of:
            return None
        if cursor!=start:
            saved=self.db.execute('SELECT proven,observed,payload FROM atr_er_quarter_anchor '
                                  'WHERE symbol=? AND width=? AND origin=? AND clock=?',
                                  (symbol,width,proof.open_ms,start)).fetchone()
            if saved is None:
                return None
            proven,observed,payload=saved
            state=json.loads(payload)
            need(proven==proof.proven_at_ms and proven<=observed<=as_of and state['clock']==start
                 and start==proof.open_ms+state['n']*width,'C11_ATR_ER_CHECKPOINT_CLOCK')
        outputs=[]
        anchor=(observed,json.dumps(state,allow_nan=False,sort_keys=True))
        for bar in rows:
            result=advance(state,bar,width)
            observed=max(observed,bar.received_ms)
            outputs.append(dict(result,actual_received_ms=observed))
        return state,tuple(outputs),anchor

    def apply_selected_quarter(self,symbol,proof,end,as_of,selected,*,authority=None):
        """Advance both derived recurrences, recording an as-of alternate sample."""
        need(tuple(w for w,_ in selected)==(FIVE,QUARTER),'C11_ATR_ER_SCOPE')
        pin=sha256(json.dumps(tuple((w,tuple(astuple(r) for r in rows)) for w,rows in selected),
                              separators=(',',':'),allow_nan=False).encode()).hexdigest()
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            need(authority is None or authority() is True,'C11_ATR_ER_PREP_AUTHORITY')
            prepared={}
            for width,rows in selected:
                attempt=self._project_selected_tail(symbol,width,proof,end,as_of,rows)
                if attempt is None:
                    return None
                state,outputs,anchor=attempt
                for out in outputs:
                    first=self.db.execute('SELECT basis_pin FROM atr_er_selected_sample '
                        'WHERE symbol=? AND width=? AND clock=?',
                        (symbol,width,out['source_end_ms'])).fetchone()
                    if first is not None and first[0]!=pin:
                        return None
                prepared[width]=(state,outputs,anchor)
            for width,(state,outputs,anchor) in prepared.items():
                self.db.execute('INSERT OR IGNORE INTO atr_er_quarter_anchor VALUES (?,?,?,?,?,?,?)',
                    (symbol,width,proof.open_ms,proof.proven_at_ms,end-QUARTER,*anchor))
                for out in outputs:
                    self.db.execute('INSERT OR IGNORE INTO atr_er_selected_sample VALUES (?,?,?,?,?,?,?,?,?,?)',
                        (symbol,width,out['source_end_ms'],as_of,int(out['known']),out['consecutive_bars'],
                         out['atr'],out['multiplier'],out['signed'],pin))
                observed=outputs[-1]['actual_received_ms']
                self.db.execute('INSERT INTO atr_er_checkpoint VALUES (?,?,?,?,?,?,?,?) '
                    'ON CONFLICT(symbol,width) DO UPDATE SET observed=excluded.observed,'
                    'next_open=excluded.next_open,payload=excluded.payload',
                    (symbol,width,VERSION,proof.open_ms,proof.proven_at_ms,observed,end,
                     json.dumps(state,allow_nan=False,sort_keys=True)))
            need(authority is None or authority() is True,'C11_ATR_ER_PREP_AUTHORITY')
        return {width:outputs[-1] for width,(_,outputs,_) in prepared.items()}

    def original_clock_sample(self,symbol,width,proof,end,as_of):
        """Recover a timely, unmaterialized sample without altering current state."""
        found=self.sample(symbol,width,proof,end,as_of)
        if found is not None:
            return found
        start=(end-1)//QUARTER*QUARTER
        if (width not in (FIVE,QUARTER) or start<proof.open_ms or end%width
                or not proof.proven_at_ms<=as_of or not start<end<=as_of):
            return None
        saved=self.db.execute('SELECT proven,observed,payload FROM atr_er_quarter_anchor '
                              'WHERE symbol=? AND width=? AND origin=? AND clock=?',
                              (symbol,width,proof.open_ms,start)).fetchone()
        if saved is None:
            return None
        proven,observed,payload=saved
        source=json.loads(payload)
        need(proven==proof.proven_at_ms and source['clock']==start
             and start==proof.open_ms+source['n']*width,'C11_ATR_ER_CHECKPOINT_CLOCK')
        if not proven<=observed<=as_of:
            return None
        rows=self.store.range(symbol,width,start,end,as_of)
        if not rows and width==QUARTER:
            # A wider response can arrive after the original decision even
            # though its exact native closed minute basis was already known.
            # Reuse only the original-clock verified minutes and anchor;
            # no fetch, timestamp rewrite or canonical feature promotion.
            from closed_minute_basis import project_closed_minutes
            rows=project_closed_minutes(self.store,symbol,width,start,end,as_of)
        if not rows:
            return None
        for row in rows:
            if not row.valid(width):
                return None
            result=advance(source,row,width)
            observed=max(observed,row.received_ms)
        return dict(result,actual_received_ms=observed)

    def sample(self,symbol,width,proof,end,as_of):
        if self.cursor(symbol,width,proof)<end or proof.proven_at_ms>as_of:
            return None
        row=self.db.execute('SELECT observed,known,consecutive,atr,multiplier,signed FROM atr_er_selected_sample '
                            'WHERE symbol=? AND width=? AND clock=? AND observed<=?',
                            (symbol,width,end,as_of)).fetchone()
        if row is None:
            row=self.db.execute('SELECT observed,known,consecutive,atr,multiplier,signed FROM atr_er_sample '
                                'WHERE symbol=? AND width=? AND clock=? AND observed<=?',
                                (symbol,width,end,as_of)).fetchone()
        if row is None:
            return None
        received,known,count,atr,mult,signed=row
        need(end==proof.open_ms+count*width and received>=max(end,proof.proven_at_ms),'C11_ATR_ER_SAMPLE_CLOCK')
        return dict(known=bool(known),consecutive_bars=count,atr=atr,multiplier=mult,signed=signed,
                    source_end_ms=end,available_proxy_ms=end,actual_received_ms=received)
