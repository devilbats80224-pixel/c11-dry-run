"""Original Worker single-receipt route; candidate, not a release authorization."""
import sqlite3
from dataclasses import dataclass
from threading import get_ident
from committed_projection import AuthoritativePrimaryCommit,CommittedProjection,canonical,frame_sha
from primary_coverage_gate import NativePrimaryHandoff
from canonical_guard import same_native_frame
from no_sqlite_busy import optional_observation
from bridge_protocol import Refused
from native_minute_clock import admitted_closed_clock
from warm_store_prefix import warm_prefix
from previous_five_from_minute import local_previous_five_plan, fill_previous_five
from causal_bars import FIVE,QUARTER,MINUTE

def _durable_terminal_matches(stored, bar, width, as_of):
    # The first committed row and the authenticated receipt may arrive in
    # either order. Require exact content and evidence available by this
    # callback; availability of the later observation is bound below.
    return (stored is not None and type(stored[0]) is int
            and bar.open_ms+width<=stored[0]<=as_of
            and bar.open_ms+width<=bar.received_ms<=as_of
            and stored[1:]==(bar.op,bar.high,bar.low,bar.close,bar.volume,bar.quote))


@dataclass(frozen=True)
class ReadableWarmInput:
    pair:str
    symbol:str
    end:int
    at:int
    frame_hash:str
    primary:tuple
    closed:object
    source_pin:str
    rpd_pin:str
    last_receipt:int
    durable_check:object
    quarters:tuple
    selected_quarters:tuple|None=None
    selection:tuple|None=None
    selected_feature:object=None
    late_acquisition:bool=False


class WarmReleaseBinding:
    def __init__(self,scheduler):
        self.sc=scheduler
        self.prefix={}
        self.selected=set()
        self.prepared=None
        self._retained_minutes=()
        self.claimed=set()
        self.renewal_only=set()
        self.claim_end=None
        self.refresh=None
        self.reused=set()
        self.owner=get_ident()
        self.readable={}
        self.late=None
        self.data_scope=None
        self.data_typed_proof=None
        self.data_direct_view=None
        self.typed_consumed={}
        self.typed_rpd_refused={}

    @staticmethod
    def late_quarter_prefix(store,symbol,end,as_of):
        # Keep the canonical selected rows wherever they actually exist.
        # For gaps only, construct the same closed-minute view used for the
        # terminal quarter; never synthesize a stored 15m exchange receipt.
        from itertools import groupby
        from closed_minute_basis import project_closed_minutes
        start,stop=end-260*QUARTER,end-QUARTER
        def selected(a,b):
            return store.strategy_quarters(symbol,a,b,as_of,terminal_end=end)
        prefix=selected(start,stop)
        if prefix:
            return prefix
        native={r[0] for r in store.db.execute(
            'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? '
            'AND open_ms<? AND received_ms<=?',(symbol,QUARTER,start,stop,as_of))}
        rows=[]
        for has_native,run in groupby(range(start,stop,QUARTER),native.__contains__):
            spans=tuple(run)
            a,b=spans[0],spans[-1]+QUARTER
            part=(selected(a,b) if has_native else
                  project_closed_minutes(store,symbol,QUARTER,a,b,as_of))
            if not part:
                return ()
            rows.extend(part)
        return tuple(rows)

    @staticmethod
    def late_five_basis(store,symbol,end,as_of):
        start=end-QUARTER
        native=store.range(symbol,FIVE,start,end,as_of)
        if native:
            return native,True
        from closed_minute_basis import project_closed_minutes
        derived=project_closed_minutes(store,symbol,FIVE,start,end,as_of)
        if not derived:
            return (),False
        # Reuse the existing 5m input per interval, and only derive its
        # holes from complete admitted minutes. No price comparison, no
        # synthetic raw row and no new network request.
        exact=tuple((store.range(symbol,FIVE,r.open_ms,r.open_ms+FIVE,as_of) or (r,))[0]
                    for r in derived)
        return exact,False

    def prepare_late_close(self, history, fact, *, unresolved=None):
        """Authenticate a complete close, independently of transport scope."""
        sc=self.sc
        end=fact.boundary
        now=sc.wall()
        store=sc.adapter.ready.store
        bot=sc.worker.freqtrade
        key=(fact.pair,fact.symbol,end)
        def note(stage):
            sink=getattr(sc,'note_late_phase',None)
            if callable(sink):
                try:
                    sink(fact.symbol,fact.generation,end,now,stage)
                except Exception:
                    pass  # Diagnostics cannot defer or authorize a decision.
            return False
        if (get_ident()!=self.owner or not end<=now<end+QUARTER
                or key in self.readable or (fact.pair,end) in self.claimed
                or history.store is not store or store.db.in_transaction
                or bot.config.get('dry_run') is not True or not bot.native_paper_exchange()):
            return False
        if now<end+MINUTE:
            # The normal first-minute owner retains priority. Only an
            # unresolved original same-close offer from a fenced publication
            # can use an already complete basis before the late window.
            from coordinator import Scope
            if (type(unresolved) is not Scope
                    or (unresolved.pair,unresolved.symbol,unresolved.end)!=key
                    or not unresolved.generation<fact.generation
                    or sc.plan.current(unresolved,now)):
                return False
            fresh=sc.plan.provisional_scope(fact.pair,end)
            if (type(fresh) is not Scope or
                    (fresh.pair,fresh.symbol,fresh.end,fresh.generation)!=(*key,fact.generation)
                    or not sc.plan.current(fresh,now)):
                return False
        def still_ranked():
            return sc.wall()//QUARTER*QUARTER==end and history.tap.current(fact)
        if not still_ranked():
            return note('SOURCE_NOT_CURRENT')
        origin=store.contract_segment(fact.symbol,fact.origin,now)
        if origin is None:
            return note('ORIGIN_UNAVAILABLE')
        minutes=store.range(fact.symbol,MINUTE,end-QUARTER,end,now)
        fives,raw_fives=self.late_five_basis(store,fact.symbol,end,now)
        prefix=self.late_quarter_prefix(store,fact.symbol,end,now)
        if tuple(r.open_ms for r in minutes)!=tuple(range(end-QUARTER,end,MINUTE)):
            return note('MINUTES_MISSING')
        if tuple(r.open_ms for r in fives)!=tuple(range(end-QUARTER,end,FIVE)):
            return note('FIVES_MISSING')
        if len(prefix)!=259:
            return note('QUARTER_PREFIX_MISSING')
        from closed_minute_basis import project_closed_minutes
        terminal=project_closed_minutes(store,fact.symbol,QUARTER,end-QUARTER,end,now)
        if not terminal:
            return note('TERMINAL_PROJECTION_UNAVAILABLE')
        quarters=(*prefix,*terminal)
        def checkpoint():
            row=store.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',
                                 (fact.symbol,)).fetchone()
            return row[0] if row else None
        from rpd_checkpoint import RpdState
        def exact_anchor():
            row=store.db.execute('SELECT payload FROM rpd_quarter_anchor '
                                 'WHERE symbol=? AND origin=? AND clock=?',
                                 (fact.symbol,origin.open_ms,end)).fetchone()
            return row[0] if row else None
        checkpoint_payload=checkpoint()
        cursor=RpdState.restore(checkpoint_payload) if checkpoint_payload is not None else None
        use_exact_anchor=cursor is not None and cursor.next_open>end
        if use_exact_anchor:
            # The shared history owner can already have passed this close.
            # Use only the immutable checkpoint captured at this exact close,
            # never the newer state and never rewind the shared writer.
            checkpoint_payload=exact_anchor()
            if checkpoint_payload is None:
                return note('RPD_NOT_AT_CLOSE')
            state=RpdState.restore(checkpoint_payload)
            if not origin.proven_at_ms<=state.observed<=now:
                return note('RPD_NOT_AT_CLOSE')
        elif raw_fives:
            state=store.rpd_progress(fact.symbol,end,now,authority=still_ranked)
            checkpoint_payload=state.pack() if state is not None else None
        else:
            if cursor is None:
                return note('RPD_NOT_AT_CLOSE')
            state=cursor
            if ((state.symbol,state.origin)!=(fact.symbol,origin.open_ms)
                    or state.observed>now or not end-QUARTER<=state.next_open<=end):
                return note('RPD_NOT_AT_CLOSE')
            for bar in fives:
                if bar.open_ms>=state.next_open:
                    state.advance(bar,now)
        if state is None or (state.symbol,state.origin,state.next_open)!=(fact.symbol,origin.open_ms,end):
            return note('RPD_NOT_AT_CLOSE')
        # RPD owns its verified closed 5m stream. Prove what this checkpoint
        # actually consumed, not equality to another market source or quote
        # rounding. The strategy frame independently uses the exact 1m tail.
        used=[(b.high,b.low,b.close,b.volume) for b in fives]
        if [tuple(row) for row in state.bars[-len(used):]]!=used:
            return note('RPD_LINEAGE_MISMATCH')
        closed=state.closed()
        if closed.known is not True:
            return note('RPD_NOT_KNOWN')
        material=store.recent_primary(fact.symbol,end,now,scoped_quarters=quarters,scoped_minutes=minutes)
        if material[2] is None or material[2].status=='UNKNOWN':
            return note('PRIMARY_NOT_READY')
        from pandas import DataFrame,to_datetime
        frame=DataFrame(((b.open_ms,b.op,b.high,b.low,b.close,b.volume) for b in quarters),
                        columns=('date','open','high','low','close','volume'))
        frame['date']=to_datetime(frame['date'],unit='ms',utc=True)
        identity=frame_sha(frame,end)[0]
        payload=state.pack()
        def durable():
            return (get_ident()==self.owner and not store.db.in_transaction
                and self.sc.adapter.ready.store is store and store.segment(fact.symbol)==origin
                and (exact_anchor() if use_exact_anchor else checkpoint())==checkpoint_payload
                and store.range(fact.symbol,MINUTE,end-QUARTER,end,now)==minutes
                and self.late_five_basis(store,fact.symbol,end,now)==(fives,raw_fives)
                and self.late_quarter_prefix(store,fact.symbol,end,now)==prefix)
        at=sc.wall()
        latest=max(state.observed,*(r.received_ms for r in (*minutes,*fives,*quarters)))
        if not end<=latest<=at or not still_ranked() or not durable():
            return note('EVIDENCE_NOT_DURABLE')
        source=canonical(('DURABLE_SAME_CLOSE_NATIVE_MINUTES',key,minutes,fives,quarters))
        rpd=canonical((source,checkpoint_payload,payload,origin.open_ms,origin.proven_at_ms))
        self.readable[key]=ReadableWarmInput(*key,at,identity,material,closed,source,rpd,
                                             latest,durable,quarters,quarters,late_acquisition=True)
        note('READABLE')
        return True

    def late_acquisition(self,pair,symbol,end):
        p=self.readable.get((pair,symbol,end))
        return p is not None and p.late_acquisition

    def readiness_at(self,candidate,end,now):
        if get_ident()!=self.owner or type(now) is not int or not end<=now<end+QUARTER:
            return None
        proof=self.readable.get((candidate.pair,candidate.symbol,end))
        if proof is None or now<proof.at:
            return None
        store=self.sc.adapter.ready.store
        usable=optional_observation(proof.durable_check,(store.db,))
        return proof.at if usable is True else None

    def clear_late(self):
        self.late=None

    def late_current(self,first):
        if self.late is None or self.late[0] is not first:
            return False
        _,scope,proof=self.late
        sc=self.sc
        now=sc.wall()
        bot=sc.worker.freqtrade
        return (get_ident()==self.owner and (scope.pair,scope.end) not in self.claimed
            and proof.at<=now<min(scope.expires,proof.at+60_000,scope.end+QUARTER)
            and bot.config.get('dry_run') is True and bot.native_paper_exchange()
            and (getattr(bot,'_owned_revisit_no_positions',False) is True
                 or getattr(bot,'_owned_revisit_protection_completed',False) is True)
            and getattr(bot,'_owned_revisit_reconciled',False) is True
            and sc.commit_and_decide.remaining()>sc.adapter.ready.latency_budget
            and sc.plan.current_readable_scope(scope,now))

    def arm_late(self,first,pair,end,*,minimum_generation=None):
        self.late=None
        now=self.sc.wall()
        if (first.pair,first.end)!=(pair,end):
            return False
        def emit(stage):
            if (pair,first.symbol,end) not in self.readable:
                return
            sink=getattr(self.sc,'note_late_phase',None)
            if callable(sink):
                try:
                    sink(first.symbol,first.generation,end,now,stage)
                except Exception:pass
        fresh=self.sc.plan.confirmed_readable_scope(pair,end)
        if (fresh is None or (fresh.pair,fresh.symbol,fresh.end)!=(pair,first.symbol,end)
                or fresh.generation<first.generation
                or (minimum_generation is not None and
                    fresh.generation<minimum_generation)):
            emit('READABLE_SCOPE_NOT_CURRENT')
            return False
        if minimum_generation is None and (pair,end) in self.renewal_only:return False
        if minimum_generation is not None and ((pair,end) not in self.renewal_only or minimum_generation<=first.generation):return False
        proof=self.readable.get((fresh.pair,fresh.symbol,fresh.end))
        if proof is None or (self.sc.plan.current(first,now) and not proof.late_acquisition):
            return False
        self.late=(first,fresh,proof)
        if not self.late_current(first):
            self.late=None
            return False
        emit('REVISIT_ARMED')
        return True

    def publish_late(self,pair,end,frame,callback):
        if self.late is None:
            return None
        first,s,p=self.late
        if (s.pair,s.end)!=(pair,end):
            return None
        if not self.late_current(first):
            return 'HOLD_ORIGINAL_PUBLISHER_LEASE',None
        sc=self.sc
        bot=sc.worker.freqtrade
        store=sc.adapter.ready.store
        candidate=sc.plan.accepted_readable_candidate(s,sc.wall())
        if candidate is None or hasattr(bot,'_c11_native_primary_handoff'):
            return 'HOLD_NO_ORIGINAL_ACCEPTED_RANK',None
        at=sc.wall()
        before=frame()
        same=optional_observation(lambda:same_native_frame(store,s,before,at,
            quarter_view=getattr(p,'selected_quarters',None)),(store.db,))
        if same!=p.frame_hash:
            return 'HOLD_ANALYZER_NOT_DURABLE_NATIVE_FRAME',None
        key=(s.pair,s.symbol,s.generation,s.end)
        seal=AuthoritativePrimaryCommit(*key,at,s.expires,p.last_receipt,p.source_pin,p.frame_hash,
                                       canonical(p.primary),canonical(p.closed),p.rpd_pin)
        ok=lambda:self.late_current(first)
        identity=sc.plan._id(candidate)
        def exact_current(c):
            # The native bot can authenticate the same publication again
            # while consuming input. Do not confuse a fresh Python object
            # with a different signed market identity or reopen its clock.
            return type(c) is type(candidate) and sc.plan._id(c)==identity and ok()
        projector=CommittedProjection(wall=sc.wall,
            native_owner_lookup=lambda *k:seal if k==key and ok() else None,
            current_authority=lambda c,r,t:r is seal and exact_current(c),
            trusted_rpd_pin=lambda c,e,t:p.rpd_pin if e==end and exact_current(c) else None,
            verified_ready_at=lambda c,r,t:p.at if r is seal and exact_current(c) else None)
        try:
            event=projector.project(seal,candidate,before,p.primary,p.closed)
        except ValueError:
            if not ok():return 'HOLD_ORIGINAL_PUBLISHER_LEASE',None
            raise
        gate=NativePrimaryHandoff(wall=sc.wall,original_scope=projector.still_native,
                    frame_sha=lambda p,e:frame_sha(frame(),e)[0],verified_ready_at=projector.readiness_for,
                    renewal_scope=s,
                    scoped_warm=getattr(p,'selection',None),scoped_candidate=candidate,
                    scoped_warm_feature=getattr(p,'selected_feature',None))
        bot._c11_native_primary_handoff=gate
        try:
            with gate.committed(event):
                if gate.resolve(pair,candidate,end) is None or not ok():
                    return 'HOLD_ORIGINAL_ANALYZER_CHANGED',None
                # The gate blocks reentrant publication. Spend even on an
                # exception, except for the exact neutral refusal witnessed
                # by NativeEntryOwner; that path may only rebind this quarter.
                dedupe=(pair,end)
                try:
                    output=callback()
                except BaseException:
                    self.claimed.add(dedupe)
                    raise
                if getattr(callback,'renewal_event',None) is event:
                    self.renewal_only.add(dedupe)
                else:
                    self.claimed.add(dedupe)
                return 'ORIGINAL_NATIVE_CALLBACK',output
        finally:
            del bot._c11_native_primary_handoff
            self.late=None

    def eligible(self,s,start):
        sc=self.sc
        if self.claim_end!=s.end:
            self.claim_end=s.end
            self.claimed.clear()
            self.renewal_only.clear()
            self.reused.clear()
            self.typed_consumed.clear()
            self.readable={k:v for k,v in self.readable.items() if k[-1]==s.end}
        self.prefix={k:v for k,v in self.prefix.items() if (k.generation,k.end)==(s.generation,s.end)}
        self.selected={k for k in self.selected if (k.generation,k.end)==(s.generation,s.end)}
        if sc.commit_and_decide.wants_multilane(s):
            return False
        bot=sc.worker.freqtrade
        # Already-held positions only disable the early flat shortcut.
        # After the native protection pass, ordinary authenticated market
        # data can be planned regardless of unused entry slots.
        if not (bot.config.get('dry_run') is True and
            getattr(bot,'_owned_revisit_reconciled',False) is True and
            (getattr(bot,'_owned_revisit_no_positions',False) is True or
             getattr(bot,'_owned_revisit_protection_completed',False) is True)):
            return False
        store=sc.adapter.ready.store
        x=optional_observation(lambda:warm_prefix(store,s.symbol,start,s.end,sc.wall()),(store.db,))
        if (x is None and self.refresh is not None and s not in self.reused and
            sc.plan.current(s,sc.wall())):
            captured=self.refresh.peek(s.symbol,s.end)
            if captured is not None:
                from native_history_refresh import archive_prefix
                seen,rows=captured
                def refill():
                    missing=archive_prefix(store,s.symbol,s.end,seen,rows)
                    if missing is None or not sc.plan.current(s,sc.wall()):return False
                    additions,conflicts=missing
                    if additions:
                        store.record(s.symbol,QUARTER,additions)
                        sc._count('history_native_reused_rows',len(additions))
                    if conflicts:sc._count('history_native_preserved_rows',len(conflicts))
                    return True
                try:
                    if optional_observation(refill,(store.db,)) is True:self.reused.add(s)
                except (Refused,ValueError):pass
                x=optional_observation(lambda:warm_prefix(store,s.symbol,start,s.end,sc.wall()),(store.db,))
        if type(x) is not tuple or len(x)!=2:
            x=optional_observation(lambda:local_previous_five_plan(store,s.symbol,start,s.end,sc.wall()),(store.db,))
            from previous_five_from_minute import PreviousFivePlan
            if type(x) is not PreviousFivePlan:return False
        self.prefix[s]=x
        self.selected.add(s)
        return True

    def minute_span(self,s):
        from dynamic_minute_span import select_minute_span,TERMINAL_MINUTES
        x=self.prefix[s]
        return TERMINAL_MINUTES if type(x) is tuple else select_minute_span(s.end,x.items)

    def _current_reason(self,s):
        sc=self.sc
        now=sc.wall()
        bot=sc.worker.freqtrade
        if (s not in self.selected or sc.marker!=(s.generation,s.end)
                or (self.data_scope is not s and not any(owned is s for owned in sc.covers.values()))):
            return 'WARM_REVISIT_SCOPE_NOT_OWNED'
        if (bot.config.get('dry_run') is not True
                or (getattr(bot,'_owned_revisit_no_positions',False) is not True
                    and getattr(bot,'_owned_revisit_protection_completed',False) is not True)
                or getattr(bot,'_owned_revisit_reconciled',False) is not True):
            return 'WARM_REVISIT_PROTECTION_NOT_READY'
        if not s.end<=now<min(s.expires,sc.adapter.ready.effective_expiry(s,now)):
            return 'WARM_REVISIT_SOURCE_LEASE_LOST'
        if sc.adapter.ready.authority(s,now) is not True:
            return 'WARM_REVISIT_CURRENT_AUTHORITY_LOST'
        typed=getattr(self,'data_typed_proof',None)
        if typed is not None and self.data_scope is s and sc.typed_warm_terminal(s,now) is not typed:
            return 'WARM_REVISIT_SOURCE_LEASE_LOST'
        direct=self.data_direct_view
        if direct is not None and self.data_scope is s and not self._direct_current(s,direct):
            return 'WARM_REVISIT_DIRECT_RECEIPT_CHANGED'
        if sc.commit_and_decide.remaining()<=sc.adapter.ready.latency_budget:
            return 'WARM_REVISIT_OWNER_HEADROOM'
        return None

    def _current(self,s):
        return self._current_reason(s) is None

    def _report_hold(self,s,label):
        record=getattr(self.sc,'_transition',None)
        if callable(record):
            record(s,label)

    def _preview(self,s):
        sc=self.sc
        reason=self._current_reason(s)
        if reason is not None:
            self._report_hold(s,reason)
            return None
        matches=[r for r in sc.adapter._proven.values() if r.ticket.scope is s and r.ticket.lane=='1m']
        if len(matches)!=1:
            self._report_hold(s,'WARM_REVISIT_NO_WITNESSED_MINUTE')
            return None
        row=matches[0]
        prefix=self.prefix[s]
        if type(prefix) is not tuple:
            prefix=fill_previous_five(prefix,s.end,row.raw,row.received_ms)
            if prefix is None:
                self._report_hold(s,'WARM_REVISIT_PREFIX_CANNOT_COMPLETE')
                return None
        def finality(scope,minute,record):
            return (scope is s and minute is row and admitted_closed_clock(
                s.end,min(s.expires,sc.adapter.ready.effective_expiry(s,sc.wall())),
                record['request_ms'],row.received_ms,sc.wall(),row.raw))
        values=sc.adapter.normalize_native_minute(s,row,prefix_five=prefix[0],
                            prefix_quarter=prefix[1],finality=finality)
        if values is None:
            self._report_hold(s,'WARM_REVISIT_NATIVE_INPUTS_REFUSED')
            return None
        return row,values

    def renewed_source(self,s,authority):
        from native_minute_custody import load_renewed_source
        sc=self.sc
        native=load_renewed_source(sc.adapter.ready.store,s,sc.wall(),authority)
        if native is not None:return native
        shared=getattr(getattr(sc,'isolated_history',None),'primary_admission',None)
        read=getattr(shared,'renewed_terminal_input',None)
        return read(s,sc.wall(),authority) if callable(read) else None

    def prepare_archived(self,first,s):
        """Candidate authority is new; data carries only archived source and cutoff."""
        from native_minute_projection import project
        sc=self.sc
        if (first.generation>=s.generation or (first.pair,first.symbol,first.end)!=(s.pair,s.symbol,s.end)
                or not sc.plan.can_rebind_provisional(first,s,sc.wall())):
            return False
        active=sc.plan.accepted_candidate(s)
        bot=sc.worker.freqtrade
        start=sc.plan.checkpoint_cursor(bot,active,s.end) if active is not None else None
        if start==s.end and callable(getattr(sc.plan,'recover_terminal_anchor',None)):
            # Feature warmup advanced the original cursor to this close.
            # The reviewed preterminal checkpoint is an exact same-lineage
            # readback; reuse it to read archived data, never to open a wire.
            anchor=sc.plan.recover_terminal_anchor(bot,active,s.end)
            if anchor==s.end-QUARTER:
                start=anchor
        if type(start) is not int or not self.eligible(s,start):
            return False
        self.data_scope=s
        self.data_typed_proof=None
        self.prepared=None
        armed=False
        try:
            def valid():
                return (self._current(s) and sc.wall()-s.end<60_000
                        and sc.worker.freqtrade.native_paper_exchange())
            row=self.renewed_source(s,valid)
            if row is None:
                return False
            prefix=self.prefix[s]
            if type(prefix) is not tuple:
                prefix=fill_previous_five(prefix,s.end,row.raw,row.received_ms)
                if prefix is None:
                    return False
            batches=project(s.end,row.raw,row.received_ms,sc.wall(),prefix[0],prefix[1])
            if batches is None or not valid():
                return False
            if (s.pair,s.end) in self.claimed or (s.pair,s.end) in self.renewal_only:
                return False
            self.prepared=(first,s,row,batches,False)
            armed=True
            return True
        finally:
            if not armed:
                self.data_scope=None

    def _typed_rpd_witness(self,s,now):
        """Read the exact original RPD prefix/terminal state, never advance it here."""
        store=self.sc.adapter.ready.store
        try:
            return optional_observation(lambda:tuple(
                store.rpd_sample(s.symbol,clock,now) for clock in (s.end-QUARTER,s.end)
            ),(store.db,))
        except (Refused,ValueError):
            return None

    def _typed_candidate_batches(self,first,s):
        from native_minute_projection import project
        from typed_terminal_receipt import TerminalConstituentReceipt,TypedTerminalReceipt
        sc=self.sc
        bot=sc.worker.freqtrade
        now=sc.wall()
        if (s not in self.selected or sc.marker!=(s.generation,s.end)
                or (first.pair,first.symbol,first.generation,first.end)!=(s.pair,s.symbol,s.generation,s.end)
                or s.expires>first.expires or not sc.plan.current(first,now)
                or not sc.plan.current(s,now) or (s.pair,s.end) in self.renewal_only
                or bot.config.get('dry_run') is not True or not bot.native_paper_exchange()
                or getattr(bot,'_owned_revisit_reconciled',False) is not True
                or not (getattr(bot,'_owned_revisit_no_positions',False) is True
                        or getattr(bot,'_owned_revisit_protection_completed',False) is True)
                or sc.commit_and_decide.remaining()<=sc.adapter.ready.latency_budget
                or sc.plan.accepted_candidate(s) is None):
            return None
        row=sc.typed_warm_terminal(s,now)
        if type(row) not in (TerminalConstituentReceipt,TypedTerminalReceipt):
            return None
        # Do not retry a refused receipt indefinitely or require another
        # wire merely because its original durable RPD prefix arrived later.
        self.typed_rpd_refused={k:v for k,v in self.typed_rpd_refused.items() if k[1]>=s.end}
        failed=self.typed_rpd_refused.get((s.pair,s.end,s.generation))
        if failed is not None and failed[0]==row.source_proof:
            witness=self._typed_rpd_witness(s,now)
            if witness is None or not any(sample is not None for sample in witness) or witness==failed[1]:
                return None
        prefix=self.prefix[s]
        if type(prefix) is not tuple:
            prefix=fill_previous_five(prefix,s.end,row.raw,row.received_ms)
            if prefix is None:return None
        batches=project(s.end,row.raw,row.received_ms,now,prefix[0],prefix[1])
        return (row,batches) if batches is not None else None

    def typed_submission_can_wait(self,s):
        # Checked readiness only, no reservation, no database mutation and
        # no adoption of a stale generation. A failed proof leaves original
        # native submission unchanged, including its canonical START clock.
        sc=self.sc
        now=sc.wall()
        if not s.end<=now<s.expires:return False
        row=sc.typed_warm_terminal(s,now)
        used=getattr(self,'typed_consumed',{}).get((s.pair,s.end))
        if used is not None and used is row and (s.pair,s.end) in self.claimed:
            return sc.plan.current(s,now)
        if row is None or (s.pair,s.end) in self.claimed:return False
        strategy=sc.worker.freqtrade.strategy
        owner=getattr(strategy,'_c11_native_entry_owner',None)
        first=getattr(owner,'holds',{}).get(s.pair)
        if first is None:return False
        from native_entry_owner import exact_frame_end
        try:
            provider=strategy.dp.ohlcv(s.pair,'15m',copy=False,candle_type=strategy.config['candle_type_def'])
            if exact_frame_end(provider)!=s.end:return False
        except (ValueError,TypeError,KeyError,AttributeError,IndexError):
            return False
        return self._typed_candidate_batches(first,s) is not None

    def defer_original_for_physical_terminal(self,s):
        sc=self.sc; bot=sc.worker.freqtrade; now=sc.wall()
        # Previous-five plans still require separately verified older 1m
        # context, so optional terminal traffic must not delay them.
        if type(self.prefix.get(s)) is not tuple or (s.pair,s.end) in self.claimed:
            return False
        owner=getattr(bot.strategy,'_c11_native_entry_owner',None)
        first=getattr(owner,'holds',{}).get(s.pair)
        if (first is None or (first.pair,first.symbol,first.generation,first.end)!=
                (s.pair,s.symbol,s.generation,s.end) or s.expires>first.expires
                or sc.plan.current(s,now) is not True):
            return False
        from native_entry_owner import exact_frame_end
        try:
            provider=bot.strategy.dp.ohlcv(s.pair,'15m',copy=False,candle_type=bot.strategy.config['candle_type_def'])
            if exact_frame_end(provider)!=s.end:return False
        except (ValueError,TypeError,KeyError,AttributeError,IndexError):
            return False
        ready=sc.adapter.ready
        reserve=ready.latency_budget
        margin=sc.commit_and_decide.remaining()
        if margin<=reserve:
            return False
        until=min(s.expires,first.expires,ready.effective_expiry(s,now),now+margin)-reserve
        primary=getattr(getattr(sc,'isolated_history',None),'primary_admission',None)
        wait=getattr(primary,'defer_native_for_headers',None)
        return callable(wait) and wait(s,original_until=until) is True

    def prepare_typed(self,first,s):
        if (s.pair,s.end) in self.claimed:
            return False
        candidate=self._typed_candidate_batches(first,s)
        if candidate is None:
            return False
        row,batches=candidate
        self.data_scope=s
        self.data_typed_proof=row
        self.data_direct_view=None
        if not self._current(s):
            self.data_scope=None
            self.data_typed_proof=None
            return False
        self.prepared=(first,s,row,batches,False)
        return True

    def _direct_view(self,s):
        sc=self.sc
        lane=getattr(getattr(sc,'isolated_history',None),'direct_quarter',None)
        c=sc.plan.accepted_candidate(s)
        if lane is None or c is None:return 'DIRECT_15M_RECEIPT_UNAVAILABLE',None
        return optional_observation(lambda:lane.direct_terminal_view(sc.worker.freqtrade,c,s),
                (sc.adapter.ready.store.db,)) or ('DIRECT_15M_STORE_BUSY',None)

    def _direct_current(self,s,view):
        sc=self.sc
        lane=getattr(getattr(sc,'isolated_history',None),'direct_quarter',None)
        c=sc.plan.accepted_candidate(s)
        return (lane is not None and c is not None and optional_observation(
            lambda:lane.still_terminal_view(sc.worker.freqtrade,c,s,view),(sc.adapter.ready.store.db,)) is True)

    def prepare_direct(self,first,s):
        # Reuse the original selected scope and once-only analyzed callback;
        # this separate data type never makes itself a typed minute receipt.
        sc=self.sc
        bot=sc.worker.freqtrade
        if (s is None or s not in self.selected or sc.marker!=(s.generation,s.end)
                or bot.config.get('dry_run') is not True or not bot.native_paper_exchange()
                or (first.pair,first.symbol,first.generation,first.end)!=(s.pair,s.symbol,s.generation,s.end)
                or not s.expires<=first.expires or not sc.plan.current(s,sc.wall())
                or (s.pair,s.end) in self.claimed or (s.pair,s.end) in self.renewal_only):
            return False
        status,view=self._direct_view(s)
        if view is None:
            if status not in ('DIRECT_15M_RECEIPT_UNAVAILABLE','DIRECT_15M_NOT_SELECTED'):
                self._report_hold(s,status)
            return False
        self.data_scope=s
        self.data_typed_proof=None
        self.data_direct_view=view
        if not self._current(s):
            self.data_scope=None
            self.data_direct_view=None
            return False
        self._retained_minutes=()
        batches=((MINUTE,view.material[1]),(FIVE,()),(QUARTER,view.quarters))
        # Direct rows and the final real minute rows were already committed
        # by their own authenticated data paths. Do not insert synthetic bars.
        self.prepared=(first,s,view,batches,True)
        return True

    def revisit(self,first,pair,end,*,fresh_source=None):
        sc=self.sc
        self.prepared=None
        s=next((q for q in sc.covers.values() if (q.pair,q.end)==(pair,end) and q in self.selected),None)
        if s is None:return None
        # An earlier HOLD can request a revisit, but cannot authorize it.
        # Across a roster change, the fresh observed rank, selected native
        # scope, and witnessed terminal data must all be from the new rank.
        source=first if fresh_source is None else fresh_source
        within=getattr(getattr(sc,'plan',None),'strict_scope_within',None)
        if ((first.pair,first.symbol,first.end)!=(s.pair,s.symbol,s.end)
             or (source.pair,source.symbol,source.generation,source.end)!=(s.pair,s.symbol,s.generation,s.end)
             or (s.expires>source.expires and not
                 (callable(within) and within(s,source.expires,sc.wall())))
             or (pair,end) in self.claimed
             or (fresh_source is not None and
                 not (sc.plan.can_rebind_provisional(first,source,sc.wall())
                      if callable(getattr(sc.plan,'can_rebind_provisional',None))
                      else source.generation>first.generation and sc.plan.current(source,sc.wall())))):
            self._report_hold(first,'WARM_REVISIT_SCOPE_NOT_OWNED')
            return False
        reason=self._current_reason(s)
        if reason is not None:
            self._report_hold(s,reason)
            return False
        by_ticket={ticket:key for key,ticket in sc.tickets.items()}
        sc.queue.accept_completed_original_scope(s,
            lambda native:sc._accept_existing_native(native,by_ticket,nowait=True))
        ready=self._preview(s)
        if ready is None:return False
        self.prepared=(first,s,*ready,False)
        return True

    def _atomic_detail(self,s,kind,label):
        sc=self.sc
        first=getattr(sc,'first_gate',None)
        if first is not None:
            first.note(s.generation,s.symbol,kind,label,sc.wall())

    def frame(self,first):
        if self.prepared is None or self.prepared[0] is not first:return None
        sc=self.sc
        a,s,row,batches,committed=self.prepared
        if not self._current(s):
            self._atomic_detail(s,'atomic_refusal','ATOMIC_AUTHORITY_BEFORE_ROWS')
            return ()
        store=sc.adapter.ready.store
        if not committed:
            self._retained_minutes=()
            def write():
                store.owner_atomic_phases=()
                try:
                    from native_minute_custody import ArchivedMinuteInput
                    archived=type(row) is ArchivedMinuteInput
                    typed=row is getattr(self,'data_typed_proof',None) and self.data_scope is s
                    archive_verified=(archived and self.data_scope is s
                                      and row==self.renewed_source(s,lambda:self._current(s)))
                    if archived and not archive_verified:
                        raise Refused('C11_WARM_SELECTION_SOURCE')
                    self._retained_minutes=store.record_owner_primary_batch(
                        s.symbol,batches,lambda:self._current(s),scope=s,wall=sc.wall,preserve_warm_prefix=True,
                        warm_receipt=row if typed or archive_verified or hasattr(row,'ticket') else None,
                        warm_archive_verified=archive_verified)
                    return True
                finally:
                    for phase in store.owner_atomic_phases:
                        self._atomic_detail(s,'atomic_phase',phase)
            def busy(code):
                self._atomic_detail(s,'atomic_refusal',
                    'ATOMIC_SQLITE_BUSY' if code==sqlite3.SQLITE_BUSY else 'ATOMIC_SQLITE_LOCKED')
            try:
                outcome=optional_observation(write,(store.db,),on_busy=busy)
                if outcome is not True:return ()
            except (Refused,ValueError) as exc:
                reason={
                    'C11_OWNER_BATCH_SHAPE':'ATOMIC_BATCH_SHAPE',
                    'C11_OWNER_BATCH_AUTHORITY':'ATOMIC_AUTHORITY_UNSPECIFIED',
                    'C11_CANDLE_CAUSAL_ROW':'ATOMIC_INVALID_ROW',
                    'C11_WARM_SELECTION_SOURCE':'ATOMIC_WARM_MINUTE_SELECTION_UNPROVED',
                    'C11_CLOSED_CANDLE_CHANGED':'ATOMIC_CANONICAL_CONFLICT',
                }.get(str(exc),'ATOMIC_OTHER_REFUSED')
                self._atomic_detail(s,'atomic_refusal',reason)
                if reason=='ATOMIC_CANONICAL_CONFLICT':
                    for label in getattr(store,'owner_atomic_conflict',()):
                        self._atomic_detail(s,'atomic_refusal',label)
                return ()
        if not self._current(s):
            self._atomic_detail(s,'atomic_refusal','ATOMIC_AUTHORITY_AFTER_ROWS')
            return ()
        self.prepared=(a,s,row,batches,True)
        return batches[-1][1]

    def frame_current(self,first):
        p=self.prepared
        return p is not None and p[0] is first and self._current(p[1])

    def publish(self,s,frame,callback):
        sc=self.sc
        p=self.prepared
        if p is None or not p[-1] or p[1] is not s or not self._current(s):
            return 'HOLD_NATIVE_MINUTE_NOT_COMMITTED',None
        key=(s.pair,s.symbol,s.generation,s.end)
        dedupe=(s.pair,s.end)
        bot=sc.worker.freqtrade
        store=sc.adapter.ready.store
        if (dedupe in self.claimed or dedupe in self.renewal_only
                or store.db.in_transaction or hasattr(bot,'_c11_native_primary_handoff')):
            return 'HOLD_ALREADY_DRAINED',None
        candidate=sc.plan.accepted_candidate(s)
        if candidate is None or (candidate.pair,candidate.symbol,candidate.generation)!=key[:3]:
            return 'HOLD_NO_ORIGINAL_ACCEPTED_RANK',None
        _,_,receipt,batches,_=p
        now=sc.wall()
        before=frame()
        direct=receipt is self.data_direct_view
        terminal_batches=tuple((w,tuple(r for r in rows if r.open_ms>=s.end-QUARTER)) for w,rows in batches)
        def stored_selection():
            read=getattr(store,'warm_minute_selection',None)
            return read(s.symbol,s.end,s.generation,receipt.source_proof,sc.wall()) if callable(read) and not direct else None
        try:
            selection=stored_selection()
        except (Refused,ValueError):
            return 'HOLD_NATIVE_RPD_LINEAGE',None
        if selection is not None and selection!=terminal_batches:
            return 'HOLD_NATIVE_RPD_LINEAGE',None
        quarters=batches[-1][1] if selection is not None or direct else None
        identity=(same_native_frame(store,s,before,now,quarter_view=quarters)
                  if quarters is not None else same_native_frame(store,s,before,now))
        if identity is None:return 'HOLD_ANALYZER_NOT_DURABLE_NATIVE_FRAME',None
        terminal=tuple((w,r) for w,rows in terminal_batches for r in rows)
        query='SELECT received_ms,op,high,low,close,volume,quote FROM candle WHERE symbol=? AND width=? AND open_ms=?'
        if selection is not None:
            st=optional_observation(lambda:store.rpd_progress(s.symbol,s.end,sc.wall(),
                authority=lambda:self._current(s),selected_fives=selection[1][1]),(store.db,))
        else:
            st=optional_observation(lambda:store.rpd_progress(s.symbol,s.end,sc.wall()),(store.db,))
        def no_rpd_input():
            # This never records a strategy verdict and cannot be reached
            # after callback ownership was acquired.
            if receipt is self.data_typed_proof and self._current(s):
                self.typed_rpd_refused[(s.pair,s.end,s.generation)]=(
                    receipt.source_proof,self._typed_rpd_witness(s,sc.wall()))
                callback.typed_rpd_pending=(s.pair,s.end)
            return 'HOLD_NATIVE_RPD_LINEAGE',None
        if st is None or isinstance(st,str):return no_rpd_input()
        origin=store.segment(s.symbol)
        if origin is None or (st.symbol,st.next_open,st.origin)!=(s.symbol,s.end,origin.open_ms):
            return no_rpd_input()
        packed=st.pack()
        closed=st.closed()
        if closed.known is not True:return no_rpd_input()
        material=receipt.material if direct else (store.recent_primary(s.symbol,s.end,sc.wall(),scoped_quarters=quarters,
                   scoped_minutes=selection[0][1]) if selection is not None
                  else store.recent_primary(s.symbol,s.end,sc.wall()))
        durable=[]
        terminal_retained={r.open_ms:r for r in self._retained_minutes if r.open_ms>=s.end-QUARTER}
        for width,incoming in terminal:
            bar=terminal_retained.get(incoming.open_ms,incoming) if width==MINUTE else incoming
            saved=store.db.execute(query,(s.symbol,width,bar.open_ms)).fetchone()
            if selection is None and not _durable_terminal_matches(saved,bar,width,sc.wall()):
                return 'HOLD_NATIVE_RPD_LINEAGE',None
            if selection is not None and (saved is None or saved[0]>sc.wall()):
                return 'HOLD_NATIVE_RPD_LINEAGE',None
            durable.append((width,bar.open_ms,saved))
        durable=tuple(durable)
        def durable_check():
            if (get_ident()!=self.owner or store.db.in_transaction or self.sc.adapter.ready.store is not store
                    or store.segment(s.symbol)!=origin):
                return False
            if store.db.execute('SELECT payload FROM rpd_checkpoint WHERE symbol=?',(s.symbol,)).fetchone()!=(packed,):
                return False
            if selection is not None:
                try:
                    if stored_selection()!=selection:return False
                except (Refused,ValueError):
                    return False
            for width,opened,saved in durable:
                if store.db.execute(query,(s.symbol,width,opened)).fetchone()!=saved:
                    return False
            return True
        def still():
            return self._current(s) and durable_check()
        feature=None
        if selection is not None and still():
            facts=getattr(getattr(bot,'policy',None),'facts',None)
            prepare=getattr(getattr(facts,'features',None),'selected_entry',None)
            if callable(prepare):
                try:
                    feature=optional_observation(lambda:prepare(bot,s.pair,s.end,selection,sc.wall(),
                        authority=lambda:self._current(s)),(store.db,))
                except Refused:
                    feature=None
                if feature is None:
                    self._report_hold(s,'WARM_SELECTED_ATR_NOT_READY')
        # The archived incoming receipt and the already-durable old raw
        # rows are distinct. No retained old minute is a new 5m/15m input.
        typed=receipt is self.data_typed_proof
        source_label=('AUTHENTIC_DIRECT_15M_WITH_ACTUAL_FINAL_TEN' if direct
                      else 'AUTHENTIC_TYPED_SHARED_CCXT_MINUTE_DERIVED'
                      if typed else 'AUTHENTIC_ORIGINAL_CCXT_MINUTE_DERIVED')
        proof=(source_label,key,receipt.source_proof,batches,durable)
        prior=tuple(r for r in self._retained_minutes if r.open_ms<s.end-QUARTER)
        if prior:
            proof=(*proof,('PREEXISTING_UNUSED_MINUTES',prior))
        if terminal_retained:
            proof=(*proof,('PREEXISTING_EQUIVALENT_TERMINAL_MINUTES',tuple(terminal_retained.values())))
        if selection is not None:
            proof=(*proof,('IMMUTABLE_SELECTED_MINUTE_BASIS',selection))
        provenance=canonical(proof)
        lineage=canonical((provenance,packed,origin.open_ms,origin.proven_at_ms))
        last=max(receipt.received_ms,st.observed,*(saved[0] for _,_,saved in durable),*(r.observed_ms for r in material[0]),*(r.received_ms for r in material[1]))
        at=sc.wall()
        if not s.end<=last<=at or not still():return 'HOLD_NATIVE_RPD_LINEAGE',None
        seal=AuthoritativePrimaryCommit(*key,at,s.expires,last,provenance,identity,
                                       canonical(material),canonical(closed),lineage)
        projector=CommittedProjection(wall=sc.wall,native_owner_lookup=lambda *k:seal if k==key and still() else None,
            current_authority=lambda _c,r,_t:r is seal and still(),
            trusted_rpd_pin=lambda c,e,_t:lineage if (c.pair,c.symbol,c.generation,e)==key and still() else None)
        event=projector.project(seal,candidate,before,material,closed,
                                direct_terminal=receipt if direct else None)
        if selection is not None:
            try:
                ready=optional_observation(lambda:store.accept_warm_basis(s.symbol,s.end,s.generation,
                    receipt.source_proof,sc.wall(),lambda:self._current(s)),(store.db,))
            except (Refused,ValueError):
                ready=None
            if ready is not True or not still():
                return 'HOLD_WARM_PRIOR_VIEW_NOT_PINNED',None
        # Record the earliest actual owner-proved complete input. This grants
        # no stale rank permission, and source-clock refresh never restamps it.
        key_input=(s.pair,s.symbol,s.end)
        if not direct:
            self.readable.setdefault(key_input,ReadableWarmInput(*key_input,at,identity,material,closed,
                              provenance,lineage,last,durable_check,tuple(batches[-1][1]),quarters,selection,feature))
        gate=NativePrimaryHandoff(wall=sc.wall,original_scope=projector.still_native,
            frame_sha=lambda _p,e:frame_sha(frame(),e)[0],renewal_scope=s,
            scoped_warm=selection,scoped_candidate=candidate,scoped_warm_feature=feature)
        bot._c11_native_primary_handoff=gate
        try:
            with gate.committed(event):
                if gate.resolve(s.pair,candidate,s.end) is None or not still():
                    return 'HOLD_ORIGINAL_ANALYZER_CHANGED',None
                self.claimed.add(dedupe)
                output=callback()
                if getattr(callback,'renewal_event',None) is event:
                    # The native owner witnessed a neutral pre-decision
                    # refusal. Only the read-only same-frame route can retry.
                    self.claimed.remove(dedupe)
                    self.renewal_only.add(dedupe)
                elif typed:
                    self.typed_consumed[dedupe]=receipt
                return 'ORIGINAL_NATIVE_CALLBACK',output
        finally:del bot._c11_native_primary_handoff



def bind_held_clock_features(original):
    """Protected Worker only; ordinary archived and entry features stay unchanged."""
    from copy import copy
    from native_protection import FeatureSpan
    if type(original) is not FeatureSpan:
        return original

    from atr_er_checkpoint import AtrErCheckpoint, PAGE, VERSION
    from atr_er_state import advance
    from closed_minute_basis import project_closed_minutes
    from bridge_protocol import need
    from json import dumps

    class HeldCloseCheckpoint(AtrErCheckpoint):
        def extend(self,symbol,width,proof,target,as_of,*,authority=None):
            if width!=QUARTER:
                return super().extend(symbol,width,proof,target,as_of,authority=authority)
            need(proof.symbol==symbol and proof.open_ms%width==target%width==0
                 and proof.open_ms<=target<=as_of and proof.proven_at_ms<=as_of,'C11_ATR_ER_SCOPE')
            need(authority is None or authority() is True,'C11_ATR_PREP_AUTHORITY')
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                need(authority is None or authority() is True,'C11_ATR_PREP_AUTHORITY')
                start,observed,state=self._state(symbol,width,proof)
                if start>=target or observed>as_of:
                    return start
                stop=min(target,start+PAGE*width)
                pending=[]
                next_open=start
                for opened in range(start,stop,width):
                    rows=self.store.range(symbol,width,opened,opened+width,as_of)
                    if not rows:
                        rows=project_closed_minutes(self.store,symbol,width,opened,opened+width,as_of)
                    if not rows:break
                    bar,=rows
                    need(bar.open_ms==opened and bar.valid(width),'C11_ATR_ER_CANDLE')
                    if opened>=target-QUARTER:
                        self.db.execute('INSERT OR IGNORE INTO atr_er_quarter_anchor VALUES (?,?,?,?,?,?,?)',
                            (symbol,width,proof.open_ms,proof.proven_at_ms,opened,observed,
                             dumps(state,allow_nan=False,sort_keys=True)))
                    result=advance(state,bar,width)
                    next_open=opened+width
                    observed=max(observed,bar.received_ms)
                    pending.append((symbol,width,next_open,observed,int(result['known']),
                                    result['consecutive_bars'],result['atr'],result['multiplier'],result['signed']))
                if pending:
                    self.db.executemany('INSERT INTO atr_er_sample VALUES (?,?,?,?,?,?,?,?,?)',pending)
                    self.db.execute('INSERT INTO atr_er_checkpoint VALUES (?,?,?,?,?,?,?,?) '
                                    'ON CONFLICT(symbol,width) DO UPDATE SET observed=excluded.observed,'
                                    'next_open=excluded.next_open,payload=excluded.payload',
                                    (symbol,width,VERSION,proof.open_ms,proof.proven_at_ms,observed,next_open,
                                     dumps(state,allow_nan=False,sort_keys=True)))
                need(authority is None or authority() is True,'C11_ATR_PREP_AUTHORITY')
                return next_open

    held=copy(original)
    held.checkpoint=HeldCloseCheckpoint.__new__(HeldCloseCheckpoint)
    held.checkpoint.store=original.checkpoint.store
    held.checkpoint.db=original.checkpoint.db

    class HeldClockFeatures:
        def __getattr__(self,name):
            return getattr(original,name)

        def read_original_clock(self,*args,**kwargs):
            return held.read_original_clock(*args,**kwargs)

    return HeldClockFeatures()
