"""Compute the original NW15 outcome for otherwise unplanned candidates.
This data-only route never calls the strategy entry callback or bypasses RPD.
"""
from secrets import token_hex
from types import SimpleNamespace
from collections import deque
from threading import get_ident
from sqlite3 import OperationalError, SQLITE_BUSY, SQLITE_LOCKED
from bridge_protocol import Refused
from capture import sanitize,sanitize_sweep_subset
from causal_bars import ClosedBar,FIVE,QUARTER,MINUTE
from closed_minute_basis import missing_projection_quarters, project_closed_minutes
from rpd_checkpoint import RpdState,WARM
from c11_primary_decision_seam_v1.exact_rpd5_join import Scope, join
from minute_rollup import roll
from parallel_history_pages import PendingHistoryPages
from native_cold_minute_page import PAGE
from primary_only_route import (all_missing_pages,outcome,PrimaryMinuteJob,NW_WARM,
                                SweepMinuteJob,sweep_missing_minute_ranges,terminal_fragment)

class NativePrimaryLane:
    def __init__(self,owner,make_forwarder):
        self.owner=owner
        self.thread=get_ident()
        self.pending=PendingHistoryPages(make_forwarder,self.authority,parallel_ranges=True,audit=self.audit,
                                         receipt_authority=self.receipt_authority,
                                         retain_accepted=self.retain_expired_terminal_rows,
                                         pre_go_denial=self.terminal_pre_go_denial)
        self.recorded={}
        self.terminal_five={}
        self.vetoed=set()
        self.marker=None
        self.last=None
        self.sweep_marker=None
        self.sweep_hints={}
        self._typed_evidence={}
        self._renewable_terminal={}
        self._terminal_constituents={}
        self._deferred_native={}
        self._deferred_terminal_facts={}

    def gate(self,reason,fact=None):
        trace=getattr(self.owner,'shared_minute',None)
        emit=getattr(trace,'gate',None)
        if emit is not None:
            emit(reason,fact)

    def audit(self,job,stage,reason=None,**values):
        trace=getattr(self.owner,'shared_minute',None)
        if trace is not None:
            if reason is None:
                trace.audit(job,stage,**values)
            else:
                trace.audit(job,stage,reason,**values)

    def phase_hold(self):
        o=self.owner
        if (get_ident()!=self.thread or o.worker.freqtrade.config.get('dry_run') is not True
                or o.run.closed or not o.minute_admission.cycle_headroom()):
            return 'OWNER_CYCLE_UNAVAILABLE'
        if o.run.queue.protection_due():
            return 'PROTECTION_PRIORITY'
        return None

    def phase(self):
        return self.phase_hold() is None

    def original_wire_pending(self,s):
        return any((job.symbol,job.end)==(s.symbol,s.end)
                   for job,_,_ in self.owner.run.queue.inflight.values())

    def scope_denial(self,f,s,now):
        o=self.owner
        hold=self.phase_hold()
        if hold is not None:return hold
        if not s.end<=now<s.expires:return 'PROVISIONAL_SCOPE_OUTSIDE_LEASE'
        if not o.tap.current(f):return 'CURRENT_FACT_UNAVAILABLE'
        if not o.run.plan.current(s,now):return 'ORIGINAL_SCOPE_NOT_CURRENT'
        return None

    def scope_current(self,f,s,now):
        return self.scope_denial(f,s,now) is None

    def current_denial(self,f,s,now):
        # No new overlapping GO. An already granted exact historical or
        # terminal page has separate data-only custody under current authority.
        denial=self.scope_denial(f,s,now)
        if denial is not None:return denial
        if self.original_wire_pending(s):return 'ORIGINAL_WIRE_PENDING'
        if (s.generation,s.end,s.pair) in self.owner.run.plan.last:return 'ORIGINAL_SCOPE_ALREADY_FROZEN'
        return None

    def current(self,f,s,now):
        return self.current_denial(f,s,now) is None

    def terminal_pre_go_denial(self,j,witness):
        f,s=witness.fact,witness.scope
        if not j.valid(self.owner.run.wall()):return 'EXACT_TERMINAL_JOB_INVALID'
        if j.symbol!=f.symbol or f.generation!=j.generation:return 'TERMINAL_FACT_IDENTITY_MISMATCH'
        return self.current_denial(f,s,self.owner.run.wall())

    def receipt_authority(self,j,witness,grant):
        from typed_terminal_receipt import historical_page,terminal,terminal_fragment
        if get_ident()!=self.thread or not (terminal(j) or terminal_fragment(j) or historical_page(j)):
            return False
        f,s=witness.fact,witness.scope
        now=self.owner.run.wall()
        return (type(grant) is int and j.end<=grant<=now and j.valid(grant) and j.valid(now)
                and (j.symbol,j.generation,j.end,j.expires)==(s.symbol,s.generation,s.end,s.expires)
                and (f.symbol,f.generation,f.boundary)==(s.symbol,s.generation,s.end)
                and self.scope_current(f,s,now))

    def retain_expired_terminal_rows(self,j,witness,data):
        """Commit only immutable raw data accepted before its original lease closed."""
        from typed_terminal_receipt import TerminalFragmentReceipt,TypedTerminalReceipt
        if get_ident()!=self.thread or type(data) not in (TypedTerminalReceipt,TerminalFragmentReceipt):
            return False
        o=self.owner; f,s=witness.fact,witness.scope
        accepted=data.received_ms
        def custody():
            now=o.run.wall()
            return (s.expires<=now<s.end+QUARTER and self.phase()
                    and (f.symbol,f.generation,f.boundary)==(s.symbol,s.generation,s.end)
                    and o.tap.current(f) and data.matches(j,s,accepted))
        if not custody():
            return False
        try:
            observed=o.run.wall()
            incoming=tuple((ClosedBar(r[0],observed,*(float(r[i]) for i in (1,2,3,4,5,7))),r)
                           for r in data.raw)
            o.store.retain_authenticated_minute_rows(j.symbol,incoming,data.source_proof,observed,custody)
        except (Refused,ValueError,TypeError):
            self.audit(j,'PERSIST_REJECTED','NATIVE_BATCH_REFUSED',response_ms=accepted)
            return False
        self.audit(j,'PERSISTED',response_ms=accepted)
        return True

    def _verified_terminal_minutes(self,s,now):
        from typed_terminal_receipt import TerminalFragmentReceipt
        key=(s.symbol,s.generation,s.end)
        return {r[0] for proof in self._terminal_constituents.get(key,{}).values()
                if type(proof) is TerminalFragmentReceipt and proof.matches(proof.job,s,now)
                for r in proof.raw}

    def _deferred_terminal_current(self,s,now):
        return (now<self._deferred_native.get((s.symbol,s.generation,s.end),0)
                and not self.original_wire_pending(s))

    def resume_deferred_native(self,s):
        key=(s.symbol,s.generation,s.end)
        if key not in self._deferred_native:return
        self.pending.drain(self.complete)
        now=self.owner.run.wall()
        if not self._deferred_terminal_current(s,now) or not self.phase():return
        # Retain the actual original roster witness that bounded the wait.
        fact_ref=self._deferred_terminal_facts.get(key)
        if fact_ref is None or not self.scope_current(fact_ref,s,now):return
        verified=self._verified_terminal_minutes(s,now)
        if not verified:return
        busy=self.pending.inflight_ranges(s.symbol)
        witness=SimpleNamespace(symbol=s.symbol,fact=fact_ref,scope=s,
                                rpd_refill=False,projection_only=True)
        for a,b in sweep_missing_minute_ranges(s.end-QUARTER,s.end,verified,busy):
            if not self.phase() or not self._deferred_terminal_current(s,self.owner.run.wall()):return
            job=PrimaryMinuteJob(s.symbol,s.generation,s.end,s.expires,a,b,token_hex(16),True)
            if not terminal_fragment(job):return
            self.audit(job,'PAGE_PLANNED')
            self.pending.offer(job,witness)

    def defer_native_for_headers(self,s,*,original_until):
        # No speculative reservations count. Once an actual physical grant
        # creates a bounded wait, authenticated short replies may retry only
        # their exact remainder within that original bound.
        now=self.owner.run.wall()
        if (get_ident()!=self.thread or not self.phase() or now>=original_until
                or self.original_wire_pending(s)):
            return False
        key=(s.symbol,s.generation,s.end)
        want=set(range(s.end-QUARTER,s.end,MINUTE))
        verified=self._verified_terminal_minutes(s,now)
        remaining=want-verified
        if not remaining:return False
        if self._deferred_terminal_current(s,now):
            fact=self._deferred_terminal_facts.get(key)
            return fact is not None and self.scope_current(fact,s,now)
        times={}
        fact=None
        for job,witness,lane in self.pending.pending.values():
            if (job.symbol,getattr(job,'generation',None),getattr(job,'end',None))!=key:
                continue
            tag=getattr(lane,'tag',None)
            wire=getattr(lane,'wire',None)
            physical=getattr(wire,'physical',{}).get(tag)
            if physical is None or physical[0] is not job or not self.receipt_authority(job,witness,physical[1]):
                continue
            limit=min(original_until,physical[2])
            if now>=limit:
                continue
            owned=remaining.intersection(range(job.start,job.stop,MINUTE))
            if owned:
                fact=witness.fact
                for t in owned:times[t]=max(times.get(t,0),limit)
        if fact is None or (not remaining<=times.keys() and not verified):return False
        self._deferred_native[key]=min(times.values())
        self._deferred_terminal_facts[key]=fact
        return True

    def _deferred_receipt_current(self,j,witness,grant):
        s=witness.scope
        now=self.owner.run.wall()
        return (now<self._deferred_native.get((s.symbol,s.generation,s.end),0)
                and not self.original_wire_pending(s) and self.receipt_authority(j,witness,grant))

    def typed_terminal_receipt(self,scope,now):
        if get_ident()!=self.thread:return None
        proof=self._typed_evidence.get(scope.symbol)
        if proof is None:
            return None
        from typed_terminal_receipt import TerminalConstituentReceipt
        if type(proof) is TerminalConstituentReceipt:
            return proof if proof.matches_scope(scope,now) else None
        if now>=proof.job.expires or (scope.end,scope.generation)>(proof.job.end,proof.job.generation):
            # Do not preserve an expired in-memory route claim. Durable raw
            # data remains ordinary data and grants no new-scope ownership.
            del self._typed_evidence[scope.symbol]
            return None
        return proof if proof.matches(proof.job,scope,now) else None

    def renewed_terminal_input(self,scope,now,authority):
        """Read exact durable terminal data; never return the old typed grant."""
        from native_minute_custody import ArchivedMinuteInput
        from typed_terminal_receipt import TypedTerminalReceipt
        store=self.owner.store
        if (get_ident()!=self.thread or store.db.in_transaction
                or not scope.end<=now<min(scope.expires,scope.end+MINUTE)
                or authority() is not True):
            return None
        saved=self._renewable_terminal.get((scope.symbol,scope.end))
        if saved is None:return None
        old,proof,observed=saved
        if (type(proof) is not TypedTerminalReceipt
                or (scope.pair,scope.symbol,scope.end)!=(old.pair,old.symbol,old.end)
                or old.generation>=scope.generation
                or not proof.received_ms<=observed<=now
                or not proof.matches(proof.job,old,observed)):
            return None
        from no_sqlite_busy import optional_observation
        def check():
            rows=store.range(scope.symbol,MINUTE,scope.end-QUARTER,scope.end,now)
            if len(rows)!=len(proof.raw):return None
            for bar,raw in zip(rows,proof.raw,strict=True):
                if (bar.open_ms!=raw[0] or
                        bar.payload()!=tuple(float(raw[k]) for k in (1,2,3,4,5,7))):
                    return None
            # A second writer path may have observed identical rows later;
            # never let their availability be backdated by this receipt.
            visible=max(observed,max(bar.received_ms for bar in rows))
            if authority() is not True:return None
            return ArchivedMinuteInput(proof.raw,proof.received_ms,visible,proof.source_proof)
        return optional_observation(check,(store.db,))

    def authority(self,j,witness):
        if type(j) is SweepMinuteJob:
            return self.sweep_authority(j,witness)
        from typed_terminal_receipt import terminal
        if terminal(j):
            return self.terminal_pre_go_denial(j,witness) is None
        f,s=witness.fact,witness.scope
        return (j.valid(self.owner.run.wall()) and j.symbol==f.symbol and f.generation==j.generation
                and (self.current(f,s,self.owner.run.wall()) or
                     (terminal_fragment(j) and self._deferred_terminal_current(s,self.owner.run.wall())
                      and self.scope_current(f,s,self.owner.run.wall()))))

    def drain_buffered(self):
        # Another book can already have pumped our exact receipt this cycle.
        # Do not add a wire or touch protection timing to observe it.
        if self.phase():
            self.pending.drain(self.complete,ready_only=True)

    def tick(self,facts,headroom,*,occupied_ranges=lambda _:()):
        if get_ident()!=self.thread:return
        self.pending.drain(self.complete)
        o=self.owner
        now=o.run.wall()
        end=now//QUARTER*QUARTER
        if not end<=now<end+MINUTE:return
        hold=self.phase_hold()
        if hold is not None:
            self.gate(hold)
            return
        if end!=self.marker:
            self._typed_evidence.clear()
            self._renewable_terminal={k:v for k,v in self._renewable_terminal.items() if k[1]==end}
            self._terminal_constituents.clear()
            self._deferred_native.clear()
            self._deferred_terminal_facts.clear()
            self.marker=end
            self.recorded.clear()
            self.terminal_five.clear()
            self.vetoed.clear()
        o.check_store()
        order=sorted(facts,key=lambda f:(self.last is not None and f.symbol<=self.last,f.symbol))
        queued=deque()
        continuity=deque()
        if not order:
            self.gate('NO_CURRENT_FACTS')
        for f in order:
            hold=self.phase_hold()
            if hold is not None:
                self.gate(hold)
                return
            if f.boundary!=end:
                self.gate('WRONG_BOUNDARY',f)
                continue
            if f.origin>end-NW_WARM*QUARTER:
                self.gate('NW_LOOKBACK_UNAVAILABLE',f)
                continue
            known=self.recorded.get(f.symbol)
            if o.pending is not None and o.pending[2].symbol==f.symbol:
                self.gate('OTHER_HISTORY_PENDING',f)
                continue
            s=o.run.plan.provisional_scope(f.pair,end)
            if s is None:
                self.gate('NO_PROVISIONAL_SCOPE',f)
                continue
            if not self.current(f,s,o.run.wall()):
                self.gate('SCOPE_NOT_CURRENT',f)
                continue
            try:
                if known is None and self.classify_if_ready(f,s):
                    known=self.recorded[f.symbol]
                if not headroom():
                    self.gate('NO_PID_HEADROOM',f)
                    continue
                if known=='REQUIRES_ORIGINAL_RPD' and f.symbol not in self.vetoed:
                    self.record_verified_veto(f,s)
                rpd_refill=known=='REQUIRES_ORIGINAL_RPD' and f.symbol not in self.vetoed
                projection_only=known is not None and not rpd_refill
                if rpd_refill:
                    missing=self.missing_recent_rpd_minutes(f,s,now)
                else:
                    missing=missing_projection_quarters(o.store,f.symbol,end,now,NW_WARM)
                blank_bootstrap=getattr(o.minute_admission,'blank_bootstrap',None)
                if callable(blank_bootstrap) and blank_bootstrap(f):
                    # The raw bootstrap owns earlier minutes; a native
                    # terminal request still owns only the last quarter.
                    missing={t for t in missing if t>=end-QUARTER}
                busy=(*self.pending.inflight_ranges(f.symbol),*occupied_ranges(f.symbol))
                if not missing:continue
                pages=self.exact_primary_pages(f.symbol,end,now,missing,busy)
                # A settled no-signal is not proof of stored 1m coverage.
                # Restore missing raw minutes without reopening that verdict.
                # Give decision-bearing candidates the whole tick first.
                queue=continuity if known=='PRIMARY_NO_SIGNAL' else queued
                queue.append((SimpleNamespace(symbol=f.symbol,fact=f,scope=s,rpd_refill=rpd_refill,projection_only=projection_only),pages))
            except (Refused,ValueError):
                self.gate('PREPARATION_REFUSED',f)
                continue
        # Give each symbol one page before its siblings occupy extra budget.
        # Every page still needs a fresh per-ticket GO on the same IP budget.
        if not queued:
            queued=continuity
        while queued:
            hold=self.phase_hold()
            if hold is not None:
                self.gate(hold)
                return
            f,pages=queued.popleft()
            req=next(pages,None)
            if req is None:
                continue
            if not headroom():
                self.gate('NO_PID_HEADROOM',f.fact)
                continue
            s=f.scope
            start,stop,partial=req
            j=PrimaryMinuteJob(f.symbol,f.fact.generation,end,s.expires,start,stop,token_hex(16),partial)
            self.audit(j,'PAGE_PLANNED')
            if self.pending.offer(j,f):
                self.last=f.symbol
            # A held page stays missing. Its siblings still get this round;
            # next owner tick replans only missing quarters not already in flight.
            queued.append((f,pages))

    def sweep_authority(self,j,witness):
        o=self.owner
        f,proof=witness.fact,witness.proof
        now=o.run.wall()
        return (j.valid(now) and (j.symbol,j.generation,j.end,j.listing,j.origin)
                ==(f.symbol,f.generation,f.boundary,f.origin,proof.open_ms)
                and j.span==witness.deficit
                and self.phase() and o.tap.current(f)
                and o.store.contract_segment(j.symbol,j.listing,now)==proof
                and not any(job.symbol==j.symbol and job.end==j.end
                            for job,_,_ in o.run.queue.inflight.values()))

    def tick_sweep_history(self,facts,headroom,*,occupied_ranges=lambda _:()):
        # No position, stake or strategy gate here. This only repairs prior
        # public data for an authenticated positive OI episode.
        if not self.phase():return
        from live_signal_evidence import sweep_quarter_deficit
        from oi_deficit import read_owned_oi_tape
        from observer_store import ObserverStore
        o=self.owner;now=o.run.wall();end=now//QUARTER*QUARTER
        # OI and candles belong to different original native databases.
        # An observer-less replay has no OI evidence and cannot grant data work.
        observer=getattr(o.worker.freqtrade,'position_observer',None)
        oi_store=getattr(observer,'store',None)
        if type(oi_store) is not ObserverStore:
            return
        if self.sweep_marker!=end:
            self.sweep_hints.clear()
            self.sweep_marker=end
        for f in facts:
            if not self.phase() or not headroom():return
            if f.boundary!=end or not o.tap.current(f):continue
            try:
                now=o.run.wall()
                proof=o.store.contract_segment(f.symbol,f.origin,now)
                if proof is None or not f.origin<proof.open_ms:continue
                # At a quarter boundary the live episode can include a new
                # decision close, but the data-only recovery only adds history.
                # Cache an evaluated slice until a genuine receipt fills it.
                key=f.symbol
                cached=self.sweep_hints.get(key)
                if cached is not None and cached[0]==proof:
                    gap=cached[1]
                    if gap is None:continue
                    if (o.store.strategy_quarters(f.symbol,*gap,now)
                            or project_closed_minutes(o.store,f.symbol,QUARTER,*gap,now)):
                        cached=None
                else:cached=None
                if cached is None:
                    tape,missing=read_owned_oi_tape(oi_store,f.symbol,end,now)
                    onset=tape.episode(end) if not missing else None
                    if onset is None:continue
                    first=((onset+QUARTER-1)//QUARTER)*QUARTER
                    required=tuple(range(first,end+QUARTER,QUARTER))
                    gap=sweep_quarter_deficit(o.store,f.symbol,f.origin,proof,end,now,required)
                    self.sweep_hints[key]=(proof,gap)
                if gap is None or gap[1]>end-QUARTER:
                    # Normal foreground NW15 still owns the terminal quarter.
                    # Reevaluate later if foreground adds it.
                    if gap is not None:self.sweep_hints.pop(key,None)
                    continue
                # The strategy has proven the newest missing quarter is
                # needed. Extend only across adjacent uncovered quarters,
                # without re-reading a valid quarter or crossing the existing
                # request-size limit. The next tick reevaluates convergence.
                left,right=gap
                floor=max(((f.origin+QUARTER-1)//QUARTER)*QUARTER,right-PAGE)
                while left>floor:
                    earlier=left-QUARTER
                    if (o.store.strategy_quarters(f.symbol,earlier,left,now)
                            or project_closed_minutes(o.store,f.symbol,QUARTER,earlier,left,now)):
                        break
                    left=earlier
                gap=(left,right)
                stored=tuple(row[0] for row in o.store.db.execute(
                    'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? '
                    'AND open_ms<? AND received_ms<=?',(f.symbol,MINUTE,*gap,now)))
                busy=(*self.pending.inflight_ranges(f.symbol),*occupied_ranges(f.symbol))
                witness=SimpleNamespace(symbol=f.symbol,fact=f,proof=proof,deficit=gap)
                for left,right in sweep_missing_minute_ranges(*gap,stored,busy):
                    if not self.phase():return
                    j=SweepMinuteJob(f.symbol,f.generation,end,f.origin,proof.open_ms,
                                     gap[0],left,right,token_hex(16),gap_stop=gap[1])
                    self.audit(j,'SWEEP_PAGE_PLANNED')
                    self.pending.offer(j,witness)
            except (Refused,ValueError):
                self.gate('SWEEP_HISTORY_PREPARATION_REFUSED',f)

    def complete_sweep_history(self,j,witness,data):
        o=self.owner
        due=lambda:self.sweep_authority(j,witness)
        if not due():return
        sent,received,raw=data
        if not j.stop<=sent<=received<=o.run.wall() or not j.valid(sent) or not j.valid(received):
            self.audit(j,'PERSIST_REJECTED','SWEEP_INVALID_RECEIPT_CLOCK')
            return
        try:
            rows=sanitize_sweep_subset(raw,j.start,j.stop,sent)
            bars=tuple(ClosedBar(r[0],received,*(float(r[i]) for i in (1,2,3,4,5,7)))
                       for r in rows)
            # Concurrent owner paths may have filled some rows meanwhile.
            # Keep those immutable and insert only previously missing minutes.
            known={row[0] for row in o.store.db.execute(
                'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<?',
                (j.symbol,MINUTE,j.start,j.stop))}
            new=tuple(b for b in bars if b.open_ms not in known)
            if new:
                o.store.record_owner_primary_batch(j.symbol,((MINUTE,new),(FIVE,()),(QUARTER,())),due)
                self.audit(j,'SWEEP_MINUTES_PERSISTED',response_ms=received)
        except (Refused,ValueError,TypeError):
            self.audit(j,'PERSIST_REJECTED','SWEEP_NATIVE_BATCH_REFUSED',response_ms=received)

    def exact_primary_pages(self,symbol,end,now,missing,busy):
        # The last quarter retains its original independently typed proof.
        terminal=end-QUARTER
        for left,right in all_missing_pages(end,missing-{terminal}):
            present=tuple(r[0] for r in self.owner.store.db.execute(
                'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? '
                'AND open_ms<? AND received_ms<=?',(symbol,MINUTE,left,right,now)))
            for a,b in sweep_missing_minute_ranges(left,right,present,busy):
                yield a,b,(a%QUARTER!=0 or b%QUARTER!=0)
        if terminal in missing:
            present=tuple(r[0] for r in self.owner.store.db.execute(
                'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? '
                'AND open_ms<? AND received_ms<=?',(symbol,MINUTE,terminal,end,now)))
            for a,b in sweep_missing_minute_ranges(terminal,end,present,busy):
                yield a,b,(a,b)!=(terminal,end)

    def partial_history_aggregates(self,symbol,new,now,width):
        # Join the incoming gaps to exactly those already-admitted rows. A
        # non-contiguous missing block cannot mint a premature wider candle.
        store=self.owner.store
        arrived={bar.open_ms:bar for bar in new}
        def read(sym,width,start,stop,at):
            rows=[]
            for minute in range(start,stop,MINUTE):
                hit=arrived.get(minute)
                rows.extend((hit,) if hit is not None else store.range(sym,width,minute,minute+MINUTE,at))
            return tuple(rows)
        view=SimpleNamespace(range=read)
        fields={bar.open_ms//width*width for bar in new}
        return tuple(bar for t in sorted(fields) if not store.range(symbol,width,t,t+width,now)
                     for bar in project_closed_minutes(view,symbol,width,t,t+width,now) or ())

    def missing_recent_rpd_minutes(self,f,s,now):
        # The 15m primary has already run. Reuse it and independently collect
        # only the 1m data needed for the original 5m warmup lower bound.
        # These candles are data, never a verified strategy checkpoint.
        store=self.owner.store
        floor=((s.end-WARM*FIVE)//QUARTER)*QUARTER
        if floor<=0 or f.origin>=s.end:return set()
        state=store.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',(f.symbol,)).fetchone()
        if state is not None:
            p=RpdState.restore(state[0])
            if ((p.symbol,p.origin)==(f.symbol,f.origin) and p.observed<=now and p.next_open>=floor):
                return set()  # existing exact continuation lane handles this one
        start=max(floor,((f.origin+QUARTER-1)//QUARTER)*QUARTER)
        have={r[0] for r in store.db.execute(
            'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? AND open_ms<? AND received_ms<=?',
            (f.symbol,MINUTE,start,s.end,now))}
        return {q for q in range(start,s.end,QUARTER) if not all(t in have for t in range(q,q+QUARTER,MINUTE))}

    def classify_if_ready(self,f,s):
        o=self.owner; now=o.run.wall()
        _,minutes,r=o.store.recent_primary(f.symbol,s.end,now)
        if r is None or not minutes or not self.current(f,s,o.run.wall()):return False
        v=outcome(r.status)
        if v=='UNKNOWN':return False
        o.store.feature_status(f.symbol,s.end,now,{'NW15_PRIMARY_BEFORE_RPD':v})
        self.recorded[f.symbol]=v
        return True

    def record_verified_veto(self,f,s):
        """A witnessed veto never grants an entry or advances the owner cursor."""
        o=self.owner
        now=o.run.wall()
        witness=self.terminal_five.get(f.symbol)
        if not self.current(f,s,now) or (witness is not None and witness[:2]!=(s.generation,s.end)):
            return
        try:
            proof=o.store.segment(f.symbol)
            record=o.store.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',(f.symbol,)).fetchone()
            if proof is None or record is None or proof.open_ms!=f.origin or proof.proven_at_ms>now:
                return
            state=RpdState.restore(record[0])
            anchor=s.end-QUARTER
            if (state.symbol,state.origin)!=(f.symbol,f.origin) or state.observed>now:
                return
            if state.next_open==s.end:
                # The original feature warmup can finish RPD before this
                # optional owner lane. Prove that the sealed exact-close state
                # used the same admitted terminal basis, never an older state
                # or an inconsistent independently fetched wider candle.
                derived=project_closed_minutes(o.store,f.symbol,FIVE,anchor,s.end,now)
                stored=o.store.range(f.symbol,FIVE,anchor,s.end,now)
                fields=('op','high','low','close','volume','quote')
                if (not derived or len(stored)!=len(derived)
                        or any(a.received_ms>state.observed or
                               any(getattr(a,k)!=getattr(b,k) for k in fields)
                               for a,b in zip(stored,derived))
                        or state.bars[-len(stored):]!=[[r.high,r.low,r.close,r.volume] for r in stored]):
                    return
            else:
                if not s.end-2*QUARTER<=state.next_open<=anchor:
                    return
                # A page may already have been atomically persisted by the
                # projection/refill route, which doesn't populate terminal_five.
                # Reconstruct only the exact admitted minute window, after the
                # original checkpoint and current scope have been verified.
                bars=(witness[2] if witness is not None else
                      project_closed_minutes(o.store,f.symbol,FIVE,state.next_open,s.end,now))
                if bars is None:
                    return
                minute_five={bar.open_ms:bar for bar in bars}
                for opening in range(state.next_open,s.end,FIVE):
                    derived=minute_five.get(opening)
                    existing=o.store.range(f.symbol,FIVE,opening,opening+FIVE,now)
                    if existing and derived is not None:
                        prices=('op','high','low','close','volume','quote')
                        if any(getattr(existing[0],field)!=getattr(derived,field) for field in prices):
                            return
                    bar=existing[0] if existing else derived
                    if bar is None:
                        return
                    state.advance(bar,now)
            result,_=join(Scope(f.symbol,s.end),now,[state.closed()])
            if result=='VETO' and self.current(f,s,o.run.wall()):
                o.store.feature_status(f.symbol,s.end,now,{'RPD5_VETO_NATIVE_RECURRENCE':'VETO'})
                self.vetoed.add(f.symbol)
        except (Refused,ValueError,TypeError):
            return

    def complete(self,j,witness,data):
        if type(j) is SweepMinuteJob:
            return self.complete_sweep_history(j,witness,data)
        o=self.owner; f,s=witness.fact,witness.scope
        sent,received,raw=data
        due=lambda:self.authority(j,witness) or self._deferred_receipt_current(j,witness,sent)
        retain_raw_only=not due() and self.receipt_authority(j,witness,sent)
        from typed_terminal_receipt import HistoricalPageReceipt,TerminalFragmentReceipt,TypedTerminalReceipt,terminal_fragment
        if retain_raw_only:
            if type(data) not in (HistoricalPageReceipt,TypedTerminalReceipt,TerminalFragmentReceipt) or not data.matches(j,s,o.run.wall()):
                from typed_terminal_receipt import historical_page
                why='HISTORICAL_RECEIPT_UNPROVED' if historical_page(j) else 'TERMINAL_RECEIPT_UNPROVED'
                self.audit(j,'PERSIST_REJECTED',why)
                return
            # The original job still owns its strategy handoff. Only write
            # immutable admitted minute rows; never synthesize a terminal
            # strategy proof, wider bars, or a second callback in this path.
            due=lambda:self.receipt_authority(j,witness,sent)
        if not due():
            if not self.retain_expired_terminal_rows(j,witness,data):
                self.audit(j,'PERSIST_REJECTED','DELIVERY_SCOPE_LOST')
            return
        typed=type(data) is TypedTerminalReceipt and data.matches(j,s,o.run.wall())
        def retain_after_write():
            observed=o.run.wall()
            if typed and due() and data.matches(j,s,observed):
                self._typed_evidence[j.symbol]=data
                key=(j.symbol,j.end)
                saved=self._renewable_terminal.get(key)
                if saved is None or saved[0].generation<s.generation:
                    self._renewable_terminal[key]=(s,data,observed)
        if not j.stop<=sent<=received<=o.run.wall() or not j.valid(sent) or not j.valid(received):
            self.audit(j,'PERSIST_REJECTED','INVALID_RECEIPT_CLOCK')
            return
        try:
            if type(data) is HistoricalPageReceipt:
                if not data.matches(j,s,o.run.wall()):
                    self.audit(j,'PERSIST_REJECTED','HISTORICAL_RECEIPT_UNPROVED')
                    return
                ar=data.raw
            elif terminal_fragment(j):
                if type(data) is not TerminalFragmentReceipt or not data.matches(j,s,o.run.wall()):
                    self.audit(j,'PERSIST_REJECTED','TERMINAL_RECEIPT_UNPROVED')
                    return
                ar=data.raw
            else:
                ar=sanitize(raw,'1m',j.stop,j.n,sent,bootstrap=j.exact_partial)
            def bar(r):return ClosedBar(r[0],received,*(float(r[u]) for u in (1,2,3,4,5,7)))
            if retain_raw_only:
                incoming=tuple(map(bar,ar))
                o.store.record_owner_primary_batch(j.symbol,((MINUTE,incoming),(FIVE,()),(QUARTER,())),due)
                self.audit(j,'PERSISTED',response_ms=received)
                return
            if terminal_fragment(j):
                incoming=tuple(map(bar,ar))
                quarters=(() if getattr(witness,'projection_only',False)
                          else self.partial_history_aggregates(j.symbol,incoming,o.run.wall(),QUARTER))
                fives=(self.partial_history_aggregates(j.symbol,incoming,o.run.wall(),FIVE)
                       if getattr(witness,'rpd_refill',False) else ())
                o.store.record_owner_primary_batch(j.symbol,((MINUTE,incoming),(FIVE,fives),(QUARTER,quarters)),due)
                if due() and type(data) is TerminalFragmentReceipt and data.matches(j,s,o.run.wall()):
                    from typed_terminal_receipt import compose_terminal
                    key=(j.symbol,j.generation,j.end)
                    for prior in tuple(self._terminal_constituents):
                        if prior[0]==j.symbol and prior!=key:
                            del self._terminal_constituents[prior]
                    known=self._terminal_constituents.setdefault(key,{})
                    if len(known)<QUARTER//MINUTE:
                        known[j.ticket]=data
                    proof=compose_terminal(tuple(known.values()),s,o.run.wall())
                    if proof is not None:
                        self._typed_evidence[j.symbol]=proof
                self.audit(j,'PERSISTED',response_ms=received)
                return
            if getattr(witness,'projection_only',False):
                # Data only: enrich the 1m basis, never rewrite older wider
                # bars or revise the already recorded original verdict.
                o.store.record_owner_primary_batch(j.symbol,((MINUTE,tuple(map(bar,ar))),(FIVE,()),(QUARTER,())),due)
                self.audit(j,'PERSISTED',response_ms=received)
                retain_after_write()
                return
            if getattr(witness,'rpd_refill',False):
                incoming=tuple(map(bar,ar))
                five=(self.partial_history_aggregates(j.symbol,incoming,o.run.wall(),FIVE) if j.exact_partial
                      else tuple(bar(roll(ar[i:i+5],ar[i][0],FIVE)) for i in range(0,len(ar),5)))
                o.store.record_owner_primary_batch(j.symbol,((MINUTE,incoming),(FIVE,five),(QUARTER,())),due)
                self.audit(j,'PERSISTED',response_ms=received)
                retain_after_write()
                return
            if j.exact_partial:
                incoming=tuple(map(bar,ar))
                quarters=self.partial_history_aggregates(j.symbol,incoming,o.run.wall(),QUARTER)
                o.store.record_owner_primary_batch(j.symbol,
                    ((MINUTE,incoming),(FIVE,()),(QUARTER,quarters)),due)
                self.audit(j,'PERSISTED',response_ms=received)
                # The projected prefix is data only. The next original cycle
                # verifies the whole independent terminal and strategy input.
                return
            hist=[];terminal=[]
            for i in range(0,len(ar),15):
                subset=ar[i:i+15]
                first=subset[0][0]
                c=bar(roll(subset,first,QUARTER))
                if first==j.end-QUARTER:
                    terminal=[bar(r) for r in subset]
                hist.append(c)
            if not due():
                self.audit(j,'PERSIST_REJECTED','DELIVERY_SCOPE_LOST')
                return
            # Keep the admitted minutes for every historical page, not just the
            # terminal quarter. The same atomic store still refuses conflicting
            # already-observed rows and never rewrites them.
            o.store.record_owner_primary_batch(j.symbol,((MINUTE,tuple(map(bar,ar))),(5*MINUTE,()),(QUARTER,tuple(hist))),due)
        except (Refused,ValueError,TypeError):
            self.audit(j,'PERSIST_REJECTED','NATIVE_BATCH_REFUSED',response_ms=received)
            return
        except OperationalError as exc:
            code=getattr(exc,'sqlite_errorcode',None)
            if type(code) is int and (code&255) in (SQLITE_BUSY,SQLITE_LOCKED):
                self.audit(j,'PERSIST_REJECTED','SQLITE_BUSY',response_ms=received)
            raise
        self.audit(j,'PERSISTED',response_ms=received)
        retain_after_write()
        try:
            if due() and terminal:
                raw=ar[-30:]
                five=tuple(bar(roll(raw[i:i+5],raw[i][0],FIVE)) for i in range(0,len(raw),5))
                self.terminal_five[f.symbol]=(s.generation,s.end,five)
            if due() and self.classify_if_ready(f,s) and self.recorded[f.symbol]=='REQUIRES_ORIGINAL_RPD':
                self.record_verified_veto(f,s)
        except (Refused,ValueError,TypeError):
            self.gate('PREPARATION_REFUSED',f)

    def close(self):self.pending.close()
