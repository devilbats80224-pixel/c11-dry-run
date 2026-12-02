"""Durable, causal bars for pinned C11 admission. No inferred segment start."""
from dataclasses import astuple, dataclass
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
import json
import math
import sqlite3

from bridge_protocol import Refused, need
from c11_primary_decision_seam_v1.primary_seam import Scope, Candle15, MinuteInput, ClosedMinute
from c11_primary_decision_seam_v1.rpd5_producer import SegmentStart
from c11_primary_decision_seam_v1.exact_rpd5_join import ClosedRpdState, join
from rpd_checkpoint import RpdState

MINUTE = 60_000
FIVE = 5 * MINUTE
QUARTER = 15 * MINUTE
HOUR = 60 * MINUTE
UTC_DAY = 24 * HOUR
MAX_SEGMENT_BARS = 25_000


@dataclass(frozen=True)
class ClosedBar:
    open_ms: int
    received_ms: int
    op: float
    high: float
    low: float
    close: float
    volume: float
    quote: float

    def payload(self):
        return (self.op,self.high,self.low,self.close,self.volume,self.quote)

    def valid(self, width):
        return (type(self.open_ms) is type(self.received_ms) is int and self.open_ms >= 0
                and self.open_ms % width == 0 and self.open_ms + width <= self.received_ms
                and all(math.isfinite(x) for x in (self.op, self.high, self.low, self.close, self.volume, self.quote))
                and 0 < self.low <= min(self.op, self.close) <= max(self.op, self.close) <= self.high
                and min(self.volume, self.quote) >= 0)


class CausalBars:
    def __init__(self, path, *, read_only=False):
        self.db = sqlite3.connect(path, uri=read_only)
        if read_only:
            self.db.execute("PRAGMA query_only=ON")
            return
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS segment (
                symbol TEXT PRIMARY KEY, open_ms INTEGER NOT NULL, proven_ms INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS retained_bootstrap_contract (
                symbol TEXT PRIMARY KEY, listing_ms INTEGER NOT NULL, start_ms INTEGER NOT NULL,
                proven_ms INTEGER NOT NULL, manifest_sha TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rpd_checkpoint (
                symbol TEXT PRIMARY KEY, payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rpd_quarter_anchor (
                symbol TEXT NOT NULL, origin INTEGER NOT NULL, clock INTEGER NOT NULL,
                payload TEXT NOT NULL, PRIMARY KEY(symbol,origin,clock)
            );
            CREATE TABLE IF NOT EXISTS rpd_closed_sample_v2 (
                symbol TEXT NOT NULL, origin INTEGER NOT NULL, end_ms INTEGER NOT NULL,
                observed_ms INTEGER NOT NULL, active INTEGER NOT NULL, score REAL,
                PRIMARY KEY(symbol,origin,end_ms,observed_ms)
            );
            CREATE TABLE IF NOT EXISTS feature_status (
                symbol TEXT NOT NULL, feature TEXT NOT NULL, end_ms INTEGER NOT NULL,
                observed_ms INTEGER NOT NULL, state TEXT NOT NULL,
                PRIMARY KEY(symbol,feature)
            );
            CREATE TABLE IF NOT EXISTS candle (
                symbol TEXT NOT NULL, width INTEGER NOT NULL, open_ms INTEGER NOT NULL,
                received_ms INTEGER NOT NULL, op REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL,
                close REAL NOT NULL, volume REAL NOT NULL, quote REAL NOT NULL,
                PRIMARY KEY(symbol,width,open_ms)
            );
        """)

    def set_segment(self, proof):
        need(type(proof) is SegmentStart and type(proof.open_ms) is type(proof.proven_at_ms) is int
             and proof.open_ms % FIVE == 0 and 0 <= proof.open_ms <= proof.proven_at_ms, 'C11_RPD_SEGMENT_PROOF')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            record = self.db.execute('SELECT open_ms,proven_ms FROM segment WHERE symbol=?', (proof.symbol,)).fetchone()
            if record is None:
                self.db.execute('INSERT INTO segment VALUES (?,?,?)',
                                (proof.symbol, proof.open_ms, proof.proven_at_ms))
            else:
                need(record[0] == proof.open_ms, 'C11_RPD_GENESIS_CHANGED')

    def segment(self, symbol):
        row = self.db.execute('SELECT open_ms,proven_ms FROM segment WHERE symbol=?', (symbol,)).fetchone()
        return SegmentStart(symbol, *row) if row else None

    def contract_segment(self, symbol, listing, as_of):
        """Accept market genesis or explicitly proven local causal bootstrap."""
        proof=self.segment(symbol)
        if proof is None or proof.proven_at_ms>as_of:
            return None
        if proof.open_ms==listing:
            return proof
        if not 0<listing<proof.open_ms or proof.open_ms%QUARTER:
            return None
        tables={r[0] for r in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('retained_bootstrap_contract','cold_prefix_lineage')")}
        if len(tables)!=2:
            return None
        from atr_er_state import REQUIRED_QUARTERS
        accepted=self.db.execute(
            'SELECT 1 FROM retained_bootstrap_contract b '
            'JOIN cold_prefix_lineage l ON l.symbol=b.symbol '
            'AND l.origin=b.start_ms AND l.manifest_sha=b.manifest_sha AND l.owner_ready=b.proven_ms '
            'WHERE b.symbol=? AND b.listing_ms=? AND b.start_ms=? AND b.proven_ms=? '
            'AND l.cutoff=? AND l.cutoff<=l.source_ready AND l.source_ready<=l.owner_ready',
            (symbol,listing,proof.open_ms,proof.proven_at_ms,proof.open_ms+REQUIRED_QUARTERS*QUARTER),
        ).fetchone()
        return proof if accepted else None

    def record(self, symbol, width, rows):
        need(width in (MINUTE, FIVE, QUARTER, HOUR), 'C11_CANDLE_WIDTH')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self._record_checked_rows(symbol, width, rows)

    def _record_checked_rows(self, symbol, width, rows, *, archived_open=None, reviewed_keys=(), conflict_scope_end=None):
        for bar in rows:
            need(type(bar) is ClosedBar and bar.valid(width), 'C11_CANDLE_CAUSAL_ROW')
            if (width==QUARTER and archived_open==bar.open_ms) or (width,bar.open_ms) in reviewed_keys:
                # This exact archived key is already checked by the owner-
                # selected version under the same original transaction.
                continue
            key = (symbol, width, bar.open_ms)
            values = (bar.op, bar.high, bar.low, bar.close, bar.volume, bar.quote)
            prior = self.db.execute(
                'SELECT op,high,low,close,volume,quote FROM candle WHERE symbol=? AND width=? AND open_ms=?',
                key,
            ).fetchone()
            if prior is not None:
                if prior != values and conflict_scope_end is not None:
                    widths={MINUTE:'1M',FIVE:'5M',QUARTER:'15M'}
                    lane=widths.get(width)
                    if lane is not None:
                        category='PRICE' if prior[:4]!=values[:4] else 'QUANTITY'
                        self.owner_atomic_conflict=(
                            'ATOMIC_CANONICAL_CONFLICT_'+lane+'_'+category,
                            'ATOMIC_CANONICAL_PRIOR' if bar.open_ms+width<=conflict_scope_end-QUARTER
                            else 'ATOMIC_CANONICAL_TERMINAL',
                        )
                need(prior == values, 'C11_CLOSED_CANDLE_CHANGED')
            else:
                self.db.execute('INSERT INTO candle VALUES (?,?,?,?,?,?,?,?,?,?)', (*key, bar.received_ms, *values))

    def retain_authenticated_minute_rows(self, symbol, pairs, proof, observed, authority):
        """Keep data-only alternate observations without changing canonical rows."""
        need(not self.db.in_transaction and type(pairs) is tuple and type(proof) is str
             and len(proof)==64, 'C11_RETAIN_MINUTE_SHAPE')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            need(authority() is True, 'C11_OWNER_BATCH_AUTHORITY')
            for bar, raw in pairs:
                need(type(bar) is ClosedBar and bar.valid(MINUTE) and bar.received_ms==observed
                     and type(raw) is tuple and len(raw)==12 and raw[0]==bar.open_ms,
                     'C11_RETAIN_MINUTE_SHAPE')
                prior=self.db.execute('SELECT received_ms,op,high,low,close,volume,quote FROM candle '
                                      'WHERE symbol=? AND width=? AND open_ms=?',
                                      (symbol,MINUTE,bar.open_ms)).fetchone()
                if prior is None:
                    self._record_checked_rows(symbol,MINUTE,(bar,))
                elif prior[1:]!=bar.payload():
                    self.db.execute('CREATE TABLE IF NOT EXISTS retained_minute_observation ('
                                    'symbol TEXT NOT NULL, opened_ms INTEGER NOT NULL, '
                                    'proof TEXT NOT NULL, visible_ms INTEGER NOT NULL, '
                                    'canonical TEXT NOT NULL, observed_raw TEXT NOT NULL, '
                                    'PRIMARY KEY(symbol,opened_ms,proof))')
                    self.db.execute('INSERT OR IGNORE INTO retained_minute_observation VALUES (?,?,?,?,?,?)',
                                    (symbol,bar.open_ms,proof,observed,
                                     json.dumps(prior,separators=(',',':'),allow_nan=False),
                                     json.dumps(raw,separators=(',',':'),allow_nan=False)))
            need(authority() is True, 'C11_OWNER_BATCH_AUTHORITY')

    def stage_retained_quarter_selection(self, symbol, listing, origin, cutoff, observed,
                                         captured, manifest, quarters):
        """Owner transaction only. Bind divergent immutable rows to a complete 1m basis."""
        need(self.db.in_transaction, 'C11_RETAINED_QUARTER_OWNER_TX')
        from closed_minute_basis import project_closed_minutes
        preserved = []
        for row in quarters:
            raw = self.range(symbol, QUARTER, row.open_ms, row.open_ms + QUARTER, observed)
            if raw and raw[0].payload() != row.payload():
                preserved.append((raw[0], row))
        if not preserved:
            return ()
        basis = self.range(symbol, MINUTE, origin, cutoff, captured)
        computed = sha256(json.dumps(['owner-verified-minutes-v2', symbol, listing, origin, cutoff,
                                      [astuple(bar) for bar in basis]], separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()
        need(basis and computed == manifest, 'C11_RETAINED_QUARTER_BASIS_PIN')
        self.db.execute('CREATE TABLE IF NOT EXISTS retained_quarter_selection ('
                        'symbol TEXT NOT NULL, manifest TEXT NOT NULL, opened INTEGER NOT NULL, '
                        'captured INTEGER NOT NULL, visible INTEGER NOT NULL, '
                        'raw_pin TEXT NOT NULL, projected_pin TEXT NOT NULL, '
                        'PRIMARY KEY(symbol,manifest,opened))')
        for direct, row in preserved:
            at = row.open_ms
            expected = project_closed_minutes(self, symbol, QUARTER, at, at + QUARTER, captured)
            need(origin <= at and at + QUARTER <= cutoff and expected and
                 expected[0].payload() == row.payload(), 'C11_RETAINED_QUARTER_PROJECTION_PIN')
            values = (symbol, manifest, at, captured, observed, self._retained_bar_sha(direct),
                      self._retained_bar_sha(expected[0]))
            self.db.execute('INSERT INTO retained_quarter_selection VALUES (?,?,?,?,?,?,?)', values)
        return tuple((QUARTER, r.open_ms) for _, r in preserved)

    @staticmethod
    def _retained_bar_sha(bar):
        return sha256(json.dumps(astuple(bar), separators=(',', ':'),
                                 allow_nan=False).encode()).hexdigest()

    def accept_warm_basis(self,symbol,end,generation,source_pin,as_of,authority):
        """Pin one proven minute-derived view for use by later closes."""
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            need(callable(authority) and authority() is True,'C11_WARM_SELECTION_SOURCE')
            row=self.db.execute('SELECT payload FROM warm_minute_selection WHERE symbol=? AND boundary=? '
                                'AND generation=? AND source_pin=? AND observed<=?',
                                (symbol,end,generation,source_pin,as_of)).fetchone()
            need(row is not None,'C11_WARM_SELECTION_SOURCE')
            pin=sha256(row[0].encode()).hexdigest()
            self.db.execute('CREATE TABLE IF NOT EXISTS accepted_warm_basis (symbol TEXT, boundary INTEGER, '
                            'generation INTEGER, source_pin TEXT, applied INTEGER, rows_pin TEXT, '
                            'PRIMARY KEY(symbol,boundary))')
            previous=self.db.execute('SELECT applied,rows_pin FROM accepted_warm_basis '
                                     'WHERE symbol=? AND boundary=?',(symbol,end)).fetchone()
            if previous is None:
                self.db.execute('INSERT INTO accepted_warm_basis VALUES (?,?,?,?,?,?)',
                                (symbol,end,generation,source_pin,as_of,pin))
            else:
                need(previous[0]<=as_of and previous[1]==pin,'C11_WARM_SELECTION_SOURCE')
            need(authority() is True,'C11_WARM_SELECTION_SOURCE')
        return True

    def _accepted_warm_rows(self,symbol,width,start,end,as_of):
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accepted_warm_basis'").fetchone() is None:
            return {}
        source=self.db.execute('SELECT boundary,generation,source_pin,applied,rows_pin '
                               'FROM accepted_warm_basis WHERE symbol=? AND boundary>? '
                               'AND boundary<=? AND applied<=? ORDER BY boundary',
                               (symbol,start,end,as_of)).fetchall()
        result={}
        for boundary,generation,pin,applied,rows_pin in source:
            saved=self.db.execute('SELECT observed,payload FROM warm_minute_selection WHERE symbol=? '
                                  'AND boundary=? AND generation=? AND source_pin=?',
                                  (symbol,boundary,generation,pin)).fetchone()
            need(saved is not None and boundary<=saved[0]<=applied<=as_of
                 and sha256(saved[1].encode()).hexdigest()==rows_pin,'C11_WARM_SELECTION_SOURCE')
            view=self.warm_minute_selection(symbol,boundary,generation,pin,as_of)
            if view is not None:
                result.update((bar.open_ms,bar) for bar in dict(view)[width] if start<=bar.open_ms<end)
        return result

    def strategy_fives(self,symbol,start,end,as_of):
        rows=self.range(symbol,FIVE,start,end,as_of)
        if not rows:
            return rows
        selected=self._accepted_warm_rows(symbol,FIVE,start,end,as_of)
        return tuple(selected.get(bar.open_ms,bar) for bar in rows)

    def strategy_quarters(self, symbol, start, end, as_of, *, terminal_end=None):
        """Read proven retained projections while leaving raw observations untouched."""
        raw = self.range(symbol, QUARTER, start, end, as_of)
        if not raw:
            return raw
        from closed_minute_basis import project_closed_minutes
        strategy = {row.open_ms: row for row in raw}
        eligible_end = end if terminal_end is None else min(end, terminal_end - QUARTER)
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                           "AND name='retained_quarter_selection'").fetchone() is None:
            warm=self._accepted_warm_rows(symbol,QUARTER,start,eligible_end,as_of)
            return tuple(warm.get(bar.open_ms,bar) for bar in raw)
        selected = self.db.execute(
            'SELECT q.opened,q.captured,q.raw_pin,q.projected_pin '
            'FROM retained_quarter_selection q JOIN retained_bootstrap_contract c '
            'ON c.symbol=q.symbol AND c.manifest_sha=q.manifest '
            'JOIN segment s ON s.symbol=c.symbol AND s.open_ms=c.start_ms '
            'JOIN cold_prefix_lineage l ON l.symbol=s.symbol AND l.origin=s.open_ms '
            'AND l.manifest_sha=q.manifest AND l.owner_ready=q.visible AND l.source_ready=q.captured '
            'WHERE q.symbol=? AND c.proven_ms=q.visible AND q.visible<=? AND q.opened>=? '
            'AND q.opened+?<=? AND c.listing_ms<c.start_ms '
            'AND q.opened>=c.start_ms AND q.opened+?<=l.cutoff',
            (symbol, as_of, start, QUARTER, eligible_end, QUARTER)).fetchall()
        for at, captured, raw_pin, projected_pin in selected:
            prior = strategy[at]
            projected = project_closed_minutes(self, symbol, QUARTER, at, at + QUARTER, captured)
            need(self._retained_bar_sha(prior) == raw_pin and projected and
                 self._retained_bar_sha(projected[0]) == projected_pin,
                 'C11_RETAINED_QUARTER_READ_PIN')
            strategy[at] = projected[0]
        strategy.update(self._accepted_warm_rows(symbol,QUARTER,start,eligible_end,as_of))
        return tuple(strategy[row.open_ms] for row in raw)

    def _equivalent_retained_terminal_minutes(self, symbol, batches, end):
        """Keep complete stored minutes only if both full proofs derive exactly the same wider bars."""
        terminal=end-QUARTER
        by_open={r.open_ms:r for r in batches[0][1] if r.open_ms>=terminal}
        if any(not row.valid(MINUTE) for row in by_open.values()) or len(by_open)!=15:
            return {}
        now=max(r.received_ms for r in by_open.values())
        old=self.range(symbol,MINUTE,terminal,end,now)
        opens=tuple(range(terminal,end,MINUTE))
        if (tuple(r.open_ms for r in old)!=opens or tuple(sorted(by_open))!=opens
                or not any(row.payload()!=by_open[row.open_ms].payload() for row in old)):
            return {}
        def wide_payload(rows):
            with localcontext() as ctx:
                ctx.prec=50
                return (rows[0].op,max(r.high for r in rows),min(r.low for r in rows),
                        rows[-1].close,*(float(sum(Decimal(str(getattr(r,k))) for r in rows))
                                         for k in ('volume','quote')))
        try:
            for width, candidates in batches[1:]:
                plan={r.open_ms:r for r in candidates if r.open_ms>=terminal}
                if set(plan)!=set(range(terminal,end,width)):
                    return {}
                for opened,bar in plan.items():
                    i=(opened-terminal)//MINUTE
                    count=width//MINUTE
                    persisted=self.range(symbol,width,opened,opened+width,now)
                    if (not bar.valid(width) or len(persisted)!=1
                            or persisted[0].payload()!=bar.payload()
                            or wide_payload(old[i:i+count])!=bar.payload()
                            or wide_payload([by_open[x] for x in opens[i:i+count]])!=bar.payload()):
                        return {}
        except (ValueError,OverflowError,InvalidOperation):
            return {}
        return {r.open_ms:r for r in old}

    def _warm_immutable_minutes(self, symbol, batches, scope, as_of):
        """Select stored prefix rows only when no planned 5m aggregate depends on that new value."""
        end=scope.end
        need(scope.symbol==symbol and type(end) is int and end%QUARTER==0,
             'C11_OWNER_BATCH_SHAPE')
        need(all(type(bar) is ClosedBar for _,rows in batches for bar in rows),
             'C11_CANDLE_CAUSAL_ROW')
        fives={bar.open_ms:bar for bar in batches[1][1]}
        prefix=tuple(r for r in batches[0][1] if r.open_ms<end-QUARTER)
        selected=(self._accepted_warm_rows(symbol,FIVE,prefix[0].open_ms//FIVE*FIVE,
                                          end-QUARTER,as_of) if prefix else {})
        chosen=[]
        retained=[]
        terminal=self._equivalent_retained_terminal_minutes(symbol,batches,end)
        for bar in batches[0][1]:
            replacement=bar
            proven=terminal.get(bar.open_ms)
            if proven is not None and proven.payload()!=bar.payload():
                chosen.append(proven)
                retained.append(proven)
                continue
            if bar.valid(MINUTE) and bar.open_ms+MINUTE<=end-QUARTER:
                previous=self.range(symbol,MINUTE,bar.open_ms,bar.open_ms+MINUTE,bar.received_ms)
                if previous and previous[0].payload()!=bar.payload():
                    at=bar.open_ms//FIVE*FIVE
                    use=fives.get(at)
                    if (use is None or selected.get(at)==use
                            or self.range(symbol,FIVE,at,at+FIVE,bar.received_ms)==(use,)):
                        replacement=previous[0]
                        retained.append(replacement)
            chosen.append(replacement)
        return ((MINUTE,tuple(chosen)),*batches[1:]),tuple(retained)

    def _same_basis_historical_fives(self, symbol, originals, incoming, end, as_of):
        # The warm native wire and locally projected historic rows use two
        # exact representations (decimal before float vs fsum of stored
        # floats) of the same raw minute quantities. This is not epsilon
        # equality. Keep the first immutable historical view only when the
        # exact two algorithms are independently reproduced over all five
        # identical, already-observed minutes; never touch the terminal.
        wire = {r.open_ms: r for r in originals}
        retained = []
        for new in incoming:
            t = new.open_ms
            if not new.valid(FIVE) or t+FIVE > end-QUARTER:
                continue
            keys = tuple(range(t,t+FIVE,MINUTE))
            if any(k not in wire for k in keys):
                continue
            history = self.range(symbol,FIVE,t,t+FIVE,as_of)
            if not history or history[0].payload()==new.payload():
                continue
            old = history[0]
            rows = self.range(symbol,MINUTE,t,t+FIVE,as_of)
            if (tuple(r.open_ms for r in rows)!=keys
                    or any(r.payload()!=wire[r.open_ms].payload()
                           or not wire[r.open_ms].valid(MINUTE) for r in rows)):
                continue
            price = rows[0].op,max(r.high for r in rows),min(r.low for r in rows),rows[-1].close
            if old.payload()[:4]!=price or new.payload()[:4]!=price:
                continue
            try:
                with localcontext() as ctx:
                    ctx.prec=50
                    old_quantities = tuple(math.fsum(getattr(r,k) for r in rows) for k in ('volume','quote'))
                    new_quantities = tuple(float(sum(Decimal(str(getattr(r,k))) for r in rows))
                                           for k in ('volume','quote'))
            except (ValueError,OverflowError,InvalidOperation):
                continue
            if old.payload()[4:]==old_quantities and new.payload()[4:]==new_quantities:
                retained.append((FIVE,t))
        return tuple(retained)

    def _warm_has_terminal_conflict(self, symbol, batches, scope, as_of):
        for width,rows in batches:
            for incoming in rows:
                if incoming.open_ms<scope.end-QUARTER:
                    continue
                old=self.range(symbol,width,incoming.open_ms,incoming.open_ms+width,as_of)
                if old and old[0].payload()!=incoming.payload():
                    return True
        return False

    def _stage_warm_minute_selection(self, symbol, batches, scope, receipt, as_of, archive_verified):
        """Append a complete native minute observation; never replace raw history."""
        import re

        from minute_rollup import roll

        end=scope.end
        first=end-QUARTER
        proof=receipt.source_proof
        seen=receipt.received_ms
        raw=receipt.raw
        expiry=scope.expires
        from native_minute_custody import ArchivedMinuteInput
        from typed_terminal_receipt import TerminalConstituentReceipt,TypedTerminalReceipt
        if type(receipt) is TypedTerminalReceipt:
            source_current=receipt.matches(receipt.job,scope,as_of)
        elif type(receipt) is TerminalConstituentReceipt:
            source_current=receipt.matches_scope(scope,as_of)
        elif type(receipt) is ArchivedMinuteInput:
            source_current=archive_verified is True
        else:
            ticket=getattr(receipt,'ticket',None)
            source_current=(ticket is not None and ticket.scope is scope and ticket.lane=='1m')
        need(self.db.in_transaction and source_current and isinstance(proof,str)
             and re.fullmatch(r'[0-9a-f]{64}',proof) is not None
             and type(seen) is type(as_of) is type(expiry) is int
             and end<=seen<=as_of<expiry and type(raw) is tuple,
             'C11_WARM_SELECTION_SOURCE')
        chosen=tuple((width,tuple(r for r in rows if r.open_ms>=first))
                     for width,rows in batches)
        for width,rows in chosen:
            need(tuple(r.open_ms for r in rows)==tuple(range(first,end,width))
                 and all(r.valid(width) and r.received_ms==seen for r in rows),
                 'C11_WARM_SELECTION_SOURCE')
        original=tuple(r for r in raw if first<=r[0]<end)
        need(tuple(r[0] for r in original)==tuple(range(first,end,MINUTE)),
             'C11_WARM_SELECTION_SOURCE')
        keys=[]
        for width,rows in chosen:
            for bar in rows:
                try:
                    expected=roll(original,bar.open_ms,width)
                except (ValueError,TypeError,IndexError,ArithmeticError):
                    raise Refused('C11_WARM_SELECTION_SOURCE') from None
                need(expected is not None and
                     bar.payload()==tuple(float(expected[i]) for i in (1,2,3,4,5,7)),
                     'C11_WARM_SELECTION_SOURCE')
                stored=self.range(symbol,width,bar.open_ms,bar.open_ms+width,as_of)
                if stored and stored[0].payload()!=bar.payload():
                    keys.append((width,bar.open_ms))
        if not keys:
            return ()
        payload=json.dumps(tuple((w,tuple(astuple(r) for r in rows)) for w,rows in chosen),
                           separators=(',',':'),allow_nan=False)
        # Separate observation from the first raw row. Bind it to the
        # authenticated receipt and original owner scope in the same transaction.
        self.db.execute('CREATE TABLE IF NOT EXISTS warm_minute_selection ('
                        'symbol TEXT, boundary INTEGER, generation INTEGER, source_pin TEXT, '
                        'observed INTEGER, payload TEXT, PRIMARY KEY(symbol,boundary,generation))')
        key=(symbol,end,scope.generation)
        existing=self.db.execute('SELECT source_pin,observed,payload FROM warm_minute_selection '
                                 'WHERE symbol=? AND boundary=? AND generation=?',key).fetchone()
        if existing is None:
            self.db.execute('INSERT INTO warm_minute_selection VALUES (?,?,?,?,?,?)',
                            (*key,proof,as_of,payload))
        else:
            need(existing[0]==proof and existing[1]<=as_of and existing[2]==payload,
                 'C11_WARM_SELECTION_SOURCE')
        return tuple(keys)

    def warm_minute_selection(self, symbol, end, generation, source_pin, as_of):
        """Return the exact persisted owner view; raw reads remain unchanged."""
        if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                           "AND name='warm_minute_selection'").fetchone() is None:
            return None
        row=self.db.execute('SELECT source_pin,observed,payload FROM warm_minute_selection '
                            'WHERE symbol=? AND boundary=? AND generation=?',
                            (symbol,end,generation)).fetchone()
        if row is None:
            return None
        need(row[0]==source_pin and end<=row[1]<=as_of,'C11_WARM_SELECTION_SOURCE')
        result=tuple((width,tuple(ClosedBar(*r) for r in rows))
                     for width,rows in json.loads(row[2]))
        need(tuple(w for w,_ in result)==(MINUTE,FIVE,QUARTER)
             and all(tuple(r.open_ms for r in rows)==tuple(range(end-QUARTER,end,width))
                     and all(r.valid(width) and r.received_ms<=row[1] for r in rows)
                     for width,rows in result),'C11_WARM_SELECTION_SOURCE')
        return result

    def record_owner_primary_batch(self, symbol, batches, authority, *, historical=None, scope=None, multi=None, wall=None, revision_append=None, preserve_warm_prefix=False, warm_receipt=None, warm_archive_verified=False):
        # Only the original owner may call through its guarded session. Scope
        # callback belongs to the actual current original worker, not receipt data.
        phases=['ATOMIC_PRECHECK']
        self.owner_atomic_phases=phases
        self.owner_atomic_conflict=()
        began=False
        committing=False
        version=None
        preserved=()
        try:
            need(not self.db.in_transaction and type(batches) is tuple and
                 tuple(width for width,_ in batches)==(MINUTE,FIVE,QUARTER), 'C11_OWNER_BATCH_SHAPE')
            with self.db:
                phases.append('ATOMIC_BEGIN_ATTEMPT')
                self.db.execute('BEGIN IMMEDIATE')
                began=True
                phases.append('ATOMIC_BEGIN_OK')
                phases.append('ATOMIC_PRE_ROWS_AUTH_CHECK')
                need(authority() is True,'C11_OWNER_BATCH_AUTHORITY')
                phases.append('ATOMIC_ROWS_ENTERED')
                reviewed_keys=()
                if preserve_warm_prefix:
                    need(historical is None and multi is None and revision_append is None and scope is not None,
                         'C11_OWNER_BATCH_SHAPE')
                    original_minutes=batches[0][1]
                    clock=wall() if callable(wall) else max(
                        (r.received_ms for r in original_minutes),default=scope.end)
                    batches,preserved=self._warm_immutable_minutes(symbol,batches,scope,clock)
                    if preserved:
                        phases.append('ATOMIC_HISTORICAL_MINUTE_RETAINED')
                    ready = tuple(r for r in dict(batches)[QUARTER]
                                  if r.open_ms + QUARTER <= scope.end - QUARTER)
                    if ready:
                        as_of = wall() if callable(wall) else max(r.received_ms for r in ready)
                        viewed = self.strategy_quarters(symbol, ready[0].open_ms,
                            ready[-1].open_ms + QUARTER, as_of, terminal_end=scope.end)
                        # Only a provenance-proven alternative to the exact raw key
                        # can permit a non-equal immutable store write to be skipped.
                        raw = self.range(symbol, QUARTER, ready[0].open_ms,
                            ready[-1].open_ms + QUARTER, as_of)
                        if viewed and raw:
                            reviewed_keys = tuple((QUARTER, incoming.open_ms)
                                for incoming, direct, projected in zip(ready, raw, viewed)
                                if incoming.open_ms == direct.open_ms == projected.open_ms
                                and projected.payload() != direct.payload()
                                and incoming.payload() == projected.payload())
                    old_fives=tuple(r for r in batches[1][1] if r.open_ms<scope.end-QUARTER)
                    if old_fives:
                        known=self._accepted_warm_rows(symbol,FIVE,old_fives[0].open_ms,
                                                       scope.end-QUARTER,clock)
                        reviewed_keys+=tuple((FIVE,r.open_ms) for r in old_fives if known.get(r.open_ms)==r)
                    same_basis=self._same_basis_historical_fives(
                        symbol,original_minutes,batches[1][1],scope.end,clock)
                    if same_basis:
                        reviewed_keys+=same_basis
                        phases.append('ATOMIC_HISTORICAL_FIVE_BASIS_RETAINED')
                    if (warm_receipt is not None and
                            self._warm_has_terminal_conflict(symbol,batches,scope,clock)):
                        revised=self._stage_warm_minute_selection(
                            symbol,batches,scope,warm_receipt,clock,warm_archive_verified)
                        reviewed_keys+=revised
                        if revised:
                            phases.append('ATOMIC_WARM_MINUTE_SELECTION_RETAINED')

                if multi is not None:
                    from multilane_history_view import FrozenReadView
                    need(type(multi) is FrozenReadView and historical is None and callable(wall),'C11_OWNER_BATCH_SHAPE')
                    reviewed_keys=multi.verify_keys(self,scope,wall(),batches)
                if historical is not None:
                    from historical_version import HistoricalVersion
                    need(type(historical) is HistoricalVersion and scope.symbol==symbol,'C11_OWNER_BATCH_SHAPE')
                    version=historical.prepare(self,scope,batches)
                if version is not None:
                    for width,rows in batches:
                        self._record_checked_rows(symbol,width,rows,archived_open=version.archived_open)
                else:
                    for width,rows in batches:
                        self._record_checked_rows(symbol,width,rows,reviewed_keys=reviewed_keys,
                            conflict_scope_end=scope.end if preserve_warm_prefix else None)
                if revision_append is not None:
                    need(multi is not None and callable(revision_append)
                         and revision_append(self,scope,multi) is True,'C11_OPG_CORRECTED_LINEAGE_APPEND')
                phases.append('ATOMIC_ROWS_RETURNED')
                phases.append('ATOMIC_POST_ROWS_AUTH_CHECK')
                need(authority() is True,'C11_OWNER_BATCH_AUTHORITY')
                if version is not None:
                    need(historical.protection(scope),'C11_OWNER_BATCH_AUTHORITY')
                if multi is not None:
                    need(multi.bound(scope,wall()),'C11_OWNER_BATCH_AUTHORITY')
                phases.append('ATOMIC_COMMIT_ENTERED')
                committing=True
            phases.append('ATOMIC_COMMIT_RETURNED')
            return preserved if preserve_warm_prefix else version
        except BaseException:
            # No extra SQL nor rollback/commit control. Transaction-state only.
            try:active=self.db.in_transaction
            except Exception:active=None
            if active is True:phases.append('ATOMIC_TX_STILL_OPEN')
            elif active is None:phases.append('ATOMIC_TX_STATE_UNKNOWN')
            elif not began and 'ATOMIC_BEGIN_ATTEMPT' in phases:phases.append('ATOMIC_BEGIN_REFUSED_INACTIVE')
            elif began and not committing:phases.append('ATOMIC_ROLLBACK_CLOSED_BEFORE_COMMIT')
            elif committing:phases.append('ATOMIC_COMMIT_OUTCOME_UNCERTAIN_CLOSED')
            else:phases.append('ATOMIC_PRECHECK_REFUSED')
            raise

    def range(self, symbol, width, start, end, as_of):
        count = (end - start) // width
        need(0 < count <= MAX_SEGMENT_BARS and end - start == count * width, 'C11_CANDLE_RANGE_CAP')
        rows = tuple(ClosedBar(*row) for row in self.db.execute(
            'SELECT open_ms,received_ms,op,high,low,close,volume,quote FROM candle '
            'WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<? AND received_ms<=? ORDER BY open_ms',
            (symbol, width, start, end, as_of),
        ))
        return rows if len(rows) == count and all(bar.open_ms == start + i * width for i, bar in enumerate(rows)) else ()

    def listing_range(self, symbol, width, start, end, as_of):
        """Read an exact proven listing sequence in UTC-day windows."""
        proof = self.segment(symbol)
        if (width not in (FIVE, QUARTER) or proof is None
                or proof.open_ms != start or proof.proven_at_ms > as_of
                or not 0 < start < end <= as_of or start % width or end % width):
            return ()
        out = []
        while start < end:
            boundary = min(end, (start // UTC_DAY + 1) * UTC_DAY)
            rows = self.range(symbol, width, start, boundary, as_of)
            if not rows:
                return ()
            out.extend(rows)
            start = boundary
        return tuple(out)

    def rpd_sample(self, symbol, end, as_of):
        """Return already-proved state for this exact close, without a rewind."""
        if type(end) is not int or type(as_of) is not int or end%FIVE or end>as_of:
            return None
        proof=self.segment(symbol)
        if proof is None or proof.proven_at_ms>as_of or end<=proof.open_ms:
            return None
        # The incumbent seven-column table has a different primary key
        # and an explicit known flag. Keep it immutable and read both
        # generations for this exact close. The new table supports multiple
        # observations without replacing older proofs.
        bounds=(symbol,proof.open_ms,end,max(end,proof.proven_at_ms),as_of)
        row=None
        v2=self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='rpd_closed_sample_v2'"
        ).fetchone()
        if v2:
            row=self.db.execute(
                'SELECT observed_ms,active,score FROM rpd_closed_sample_v2 '
                'WHERE symbol=? AND origin=? AND end_ms=? AND observed_ms BETWEEN ? AND ? '
                'ORDER BY observed_ms DESC LIMIT 1',bounds,
            ).fetchone()
        legacy=frozenset(r[1] for r in self.db.execute('PRAGMA table_info(rpd_closed_sample)'))
        common={'symbol','origin','end_ms','observed_ms','active','score'}
        if legacy in (common,common|{'known'}):
            query=('SELECT observed_ms,active,score FROM rpd_closed_sample '
                   'WHERE symbol=? AND origin=? AND end_ms=? AND observed_ms BETWEEN ? AND ? ')
            if 'known' in legacy:
                query+='AND known=1 '
            saved=self.db.execute(query+'ORDER BY observed_ms DESC LIMIT 1',bounds).fetchone()
            if saved and (row is None or saved[0]>row[0]):
                row=saved
        current=self.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',(symbol,)).fetchone()
        if current:
            state=RpdState.restore(current[0])
            need((state.symbol,state.origin)==(symbol,proof.open_ms),'C11_RPD_CHECKPOINT_BINDING')
            if state.next_open==end and proof.proven_at_ms<=state.observed<=as_of:
                closed=state.closed()
                if closed.known and (row is None or closed.observed_ms>=row[0]):
                    return closed
        return ClosedRpdState(Scope(symbol,end),row[0],True,bool(row[1]),row[2]) if row else None

    @staticmethod
    def _rpd_closed_row(state):
        closed=state.closed()
        if closed.known:
            return (state.symbol,state.origin,state.next_open,state.observed,
                    int(closed.active_long),closed.last_long_score)
        return None

    def rpd_progress(self, symbol, end, as_of, *, budget=499, authority=None, selected_fives=None):
        proof=self.segment(symbol)
        if proof is None or proof.proven_at_ms>as_of or end%FIVE or end>as_of:
            return None
        need(authority is None or authority() is True,'C11_RPD_PREP_AUTHORITY')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            need(authority is None or authority() is True,'C11_RPD_PREP_AUTHORITY')
            prior=self.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',(symbol,)).fetchone()
            state=RpdState.restore(prior[0]) if prior else RpdState.start(proof)
            need(state.symbol==symbol and state.origin==proof.open_ms,'C11_RPD_CHECKPOINT_BINDING')
            if state.observed>as_of or state.next_open>end:
                return None
            initial=state.next_open
            first=initial
            previous_sample=self._rpd_closed_row(state)
            samples=[previous_sample] if previous_sample else []
            selected={}
            if selected_fives is not None:
                anchor=end-QUARTER
                need(type(selected_fives) is tuple
                     and tuple(r.open_ms for r in selected_fives)==tuple(range(anchor,end,FIVE))
                     and all(type(r) is ClosedBar and r.valid(FIVE) and r.received_ms<=as_of
                             for r in selected_fives),'C11_WARM_SELECTION_SOURCE')
                selected={r.open_ms:r for r in selected_fives}
                for at,bar in selected.items():
                    if at>=first:
                        break
                    # If another owner already advanced using different inputs,
                    # never attribute that state to this receipt. Only exact
                    # high/low/close/volume are consumed by RPD.
                    distance=(first-at)//FIVE
                    values=[bar.high,bar.low,bar.close,bar.volume]
                    if distance>len(state.bars) or state.bars[-distance]!=values:
                        saved=self.db.execute('SELECT payload FROM rpd_quarter_anchor '
                            'WHERE symbol=? AND origin=? AND clock=?',
                            (symbol,proof.open_ms,anchor)).fetchone()
                        if saved is None:
                            return None
                        state=RpdState.restore(saved[0])
                        need((state.symbol,state.origin,state.next_open)==(symbol,proof.open_ms,anchor)
                             and proof.proven_at_ms<=state.observed<=as_of,'C11_RPD_CHECKPOINT_BINDING')
                        first=anchor
                        break
            for raw in self.db.execute(
                'SELECT open_ms,received_ms,op,high,low,close,volume,quote FROM candle '
                'WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<? AND received_ms<=? '
                'ORDER BY open_ms LIMIT ?', (symbol,FIVE,first,end,as_of,budget),
            ):
                bar=selected.get(raw[0]) or ClosedBar(*raw)
                if bar.open_ms!=state.next_open:
                    break
                if bar.open_ms%QUARTER==0 and bar.open_ms>=end-QUARTER:
                    self.db.execute('INSERT OR IGNORE INTO rpd_quarter_anchor VALUES (?,?,?,?)',
                                    (symbol,proof.open_ms,bar.open_ms,state.pack()))
                state.advance(bar,as_of)
                if bar.open_ms in selected:
                    # A pinned terminal selection can revise earlier raw
                    # input; the revision is available only when committed.
                    state.observed=max(state.observed,as_of)
                row=self._rpd_closed_row(state)
                if row:
                    samples.append(row)
            if state.next_open!=first:
                need(first==initial or state.next_open==end,'C11_RPD_CHECKPOINT_BINDING')
                if selected and state.next_open==end:
                    state.observed=max(state.observed,as_of)
                self.db.execute(
                    'INSERT INTO rpd_checkpoint VALUES (?,?) ON CONFLICT(symbol) '
                    'DO UPDATE SET payload=excluded.payload',(symbol,state.pack()))
                self.db.executemany(
                    'INSERT OR IGNORE INTO rpd_closed_sample_v2 '
                    '(symbol,origin,end_ms,observed_ms,active,score) VALUES (?,?,?,?,?,?)',samples)
            need(authority is None or authority() is True,'C11_RPD_PREP_AUTHORITY')
            return state

    def feature_status(self, symbol, end, as_of, states):
        with self.db:
            self.db.executemany(
                'INSERT INTO feature_status VALUES (?,?,?,?,?) ON CONFLICT(symbol,feature) '
                'DO UPDATE SET end_ms=excluded.end_ms,observed_ms=excluded.observed_ms,state=excluded.state '
                'WHERE excluded.end_ms>=feature_status.end_ms',
                [(symbol,feature,end,as_of,status) for feature,status in states.items()],
            )

    def recent_primary(self,symbol,end,as_of,*,scoped_quarters=None,scoped_minutes=None):
        from c11_nw15_primary_signal_port_v1.primary15 import IndependentBackupCandle15,WARM as NW_WARM,classify
        independent_terminal=False
        if scoped_quarters is None:
            from closed_minute_basis import project_closed_minutes
            terminal_open=end-QUARTER
            prefix=self.strategy_quarters(symbol,end-NW_WARM*QUARTER,terminal_open,as_of,terminal_end=end)
            projected=project_closed_minutes(self,symbol,QUARTER,terminal_open,end,as_of)
            direct=() if projected else self.range(symbol,QUARTER,terminal_open,end,as_of)
            terminal=projected or direct
            quarters=(*prefix,*terminal) if prefix and terminal else ()
            independent_terminal=bool(direct)
        else:
            quarters=scoped_quarters
            need(type(quarters) is tuple and len(quarters)==NW_WARM and all(
                type(r) is ClosedBar and r.valid(QUARTER) and r.open_ms==end-(NW_WARM-i)*QUARTER
                and r.received_ms<=as_of for i,r in enumerate(quarters)),'C11_HISTORICAL_VERSION_GRID')
        if scoped_minutes is None:
            minutes=self.range(symbol,MINUTE,end-10*MINUTE,end,as_of)
            last=self.range(symbol,MINUTE,end-MINUTE,end,as_of)
        else:
            need(type(scoped_minutes) is tuple
                 and tuple(r.open_ms for r in scoped_minutes)==tuple(range(end-QUARTER,end,MINUTE))
                 and all(type(r) is ClosedBar and r.valid(MINUTE) and r.received_ms<=as_of
                         for r in scoped_minutes),'C11_WARM_SELECTION_SOURCE')
            minutes=scoped_minutes[-10:]
            last=minutes[-1:]
        candles=tuple((IndependentBackupCandle15 if independent_terminal and r.open_ms==end-QUARTER else Candle15)(
                      r.open_ms,r.close,r.received_ms) for r in quarters)
        signal=classify(end,as_of,candles,last[0].close if last else None) if quarters else None
        return candles,minutes,signal

    def inputs(self,symbol,end,as_of,*,primary=None,state=None,valid_until_ms=None):
        deadline=end+MINUTE if valid_until_ms is None else valid_until_ms
        if valid_until_ms is not None and (type(deadline) is not int or
                not end<=as_of<deadline<=end+QUARTER or primary is None or state is None):
            return None
        candles,minutes,signal=primary if primary is not None else self.recent_primary(symbol,end,as_of)
        from entry_verdict_receipt import mark_primary
        if signal is None or signal.status!='NW15_PRIMARY_SIGNAL' or not minutes or state is None:
            if signal is not None and signal.status=='NO_SIGNAL':
                mark_primary('NO_PRIMARY_SIGNAL')
            elif signal is None:
                mark_primary('NATIVE_PRIMARY_CALC_UNAVAILABLE')
            elif signal.status=='UNKNOWN':
                mark_primary(signal.reason)
            elif not minutes:
                mark_primary('MINUTE_SERIES_INCOMPLETE')
            else:
                mark_primary('RPD5_SAME_E_UNKNOWN')
            return None
        scope=Scope(symbol,end)
        status,_=join(scope,as_of,[state])
        if status!='PASS':
            mark_primary('RPD5_NOT_LONG_NONNEGATIVE' if status=='VETO' else 'NATIVE_RPD_COMMIT_NOT_PROVEN')
            return None
        return dict(scope=scope,candle_symbol=symbol,valid_until_ms=deadline,candles15=candles,
                    minutes=tuple(MinuteInput(symbol,row.received_ms,ClosedMinute(
                        row.open_ms+MINUTE,row.high,row.low,row.close)) for row in minutes),
                    rpd_segment=None,completed_bars5=(),rpd_checkpoint=state)
