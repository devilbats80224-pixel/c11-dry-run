"""Data-only public 15m backup. Never produces a strategy or a minute receipt."""
from dataclasses import dataclass
from secrets import token_hex
from exact_symbol import quote_contract_shape
Q=900_000

@dataclass(frozen=True)
class DirectQuarterJob:
    symbol: str
    generation: int
    end: int
    start: int
    stop: int
    expires: int
    ticket: str

    @property
    def n(self):
        return (self.stop-self.start)//Q

    @property
    def weight(self):
        return 2 if self.n>=100 else 1

    def valid(self,now):
        return (quote_contract_shape(self.symbol) and all(type(v) is int for v in
                (self.generation,self.end,self.start,self.stop,self.expires,now))
                and self.generation>0 and self.end<=now<self.expires<=self.end+60_000
                and 0<self.start<self.stop<=self.end and self.start%Q==self.stop%Q==self.end%Q==0
                and 1<=self.n<=495)

    def child(self):
        return dict(symbol=self.symbol,start=self.start,stop=self.stop,count=self.n,
                    width=Q,direct_quarter=True)

@dataclass(frozen=True)
class DirectTerminalView:
    job: DirectQuarterJob
    row: object
    material: tuple
    quarters: tuple

    @property
    def received_ms(self):
        return self.row.received_ms

    @property
    def source_proof(self):
        from committed_projection import canonical
        return canonical((self.job.symbol,self.job.generation,self.job.end,
                          self.job.start,self.job.stop,self.job.ticket,self.row))

class DirectQuarterLane:
    """One slot per symbol on the existing async forwarding peer."""
    def __init__(self,wire,store,wall,mono,covers):
        self.wire,self.store,self.wall,self.mono,self.covers=wire,store,wall,mono,covers
        self.pending={}
        self.last_terminal={}

    @staticmethod
    def _same_publication(a,b):
        return (a.symbol,a.pair,a.generation,a.rank,a.ratio,a.received_at)==(
                b.symbol,b.pair,b.generation,b.rank,b.ratio,b.received_at)

    def _ranked(self,bot,c):
        # EntryFeed intentionally makes a new Ranked object at each read.
        # Recheck the identical immutable publication against a fresh
        # authenticated observation, without extending the original lease.
        now=self.mono()
        return now<c.expires_ns and any(
            self._same_publication(c,row) and now<row.expires_ns and bot.observed_ranked(row)
            for row in bot.feed.latest_owner_observation)

    def validated_terminal_inputs(self,bot,c,scope):
        """Read data-only inputs, not a strategy authority or a fabricated minute."""
        from causal_bars import MINUTE
        from c11_nw15_primary_signal_port_v1.primary15 import IndependentBackupCandle15
        now=self.wall()
        proof=self.last_terminal.get(scope.symbol)
        if (proof is None or not self._same_publication(proof[0],c) or not self._ranked(bot,c)
                or self.mono()>=c.expires_ns or (c.pair,c.symbol,c.generation)!=(scope.pair,scope.symbol,scope.generation)
                or not scope.end<=now<scope.expires):
            return 'DIRECT_15M_RECEIPT_UNAVAILABLE',None
        _,job,row=proof
        if (job.symbol,job.generation,job.end)!=(scope.symbol,scope.generation,scope.end) or not job.valid(now):
            return 'DIRECT_15M_RECEIPT_UNAVAILABLE',None
        end=scope.end
        if self.store.range(scope.symbol,Q,end-Q,end,now)!=(row,):
            return 'DIRECT_15M_RECEIPT_UNAVAILABLE',None
        if not self.store.range(scope.symbol,MINUTE,end-10*MINUTE,end,now):
            return 'MINUTE_SERIES_INCOMPLETE',None
        bars,minutes,signal=self.store.recent_primary(scope.symbol,end,now)
        if not bars or type(bars[-1]) is not IndependentBackupCandle15 or signal is None:
            return 'DIRECT_15M_NOT_SELECTED',None
        if signal.status=='UNKNOWN':return signal.reason,None
        return 'DIRECT_15M_WITH_AUTHENTIC_FINAL_TEN',(bars,minutes,signal)

    def direct_terminal_view(self,bot,c,scope):
        status,material=self.validated_terminal_inputs(bot,c,scope)
        if material is None:
            return status,None
        _,job,row=self.last_terminal[scope.symbol]
        end=scope.end
        prefix=self.store.strategy_quarters(scope.symbol,end-len(material[0])*Q,end-Q,
                                            self.wall(),terminal_end=end)
        quarters=(*prefix,row)
        if len(quarters)!=len(material[0]) or tuple((b.open_ms,b.close,b.received_ms) for b in quarters)!=tuple(
                (b.open_ms,b.close,b.observed_ms) for b in material[0]):
            return 'DIRECT_15M_STORED_VIEW_CHANGED',None
        return status,DirectTerminalView(job,row,material,quarters)

    def still_terminal_view(self,bot,c,scope,view):
        from causal_bars import MINUTE
        from closed_minute_basis import project_closed_minutes
        now=self.wall()
        proof=self.last_terminal.get(scope.symbol)
        if (proof is None or not self._same_publication(proof[0],c) or proof[1] is not view.job or proof[2] is not view.row
                or not self._ranked(bot,c) or self.mono()>=c.expires_ns or not scope.end<=now<scope.expires
                or not view.job.valid(now)):
            return False
        end=scope.end
        if (self.store.range(scope.symbol,Q,end-Q,end,now)!=(view.row,)
                or project_closed_minutes(self.store,scope.symbol,Q,end-Q,end,now)
                or self.store.range(scope.symbol,MINUTE,end-len(view.material[1])*MINUTE,end,now)!=view.material[1]):
            return False
        return self.store.strategy_quarters(scope.symbol,end-len(view.quarters)*Q,end-Q,now,
                                            terminal_end=end)==view.quarters[:-1]

    def cycle(self,bot,candidates,due):
        from closed_minute_basis import project_closed_minutes
        from causal_bars import MINUTE,ClosedBar
        from bridge_protocol import Refused
        self.wire.pump()
        for symbol,(candidate,job,row) in tuple(self.last_terminal.items()):
            if not job.valid(self.wall()) or not self._ranked(bot,candidate):
                del self.last_terminal[symbol]
        for symbol,(lane,job,candidate) in tuple(self.pending.items()):
            if not lane.authority(job):
                lane.close()
                del self.pending[symbol]
                continue
            if (reply:=lane.tick()) is None:
                continue
            del self.pending[symbol]
            actual,payload=reply
            if actual is not job or payload is None:
                continue
            _,received,rows=payload
            bars=tuple(ClosedBar(r[0],received,*(float(r[i]) for i in (1,2,3,4,5,7))) for r in rows
                       if not self.store.range(symbol,Q,r[0],r[0]+Q,self.wall())
                       and not project_closed_minutes(self.store,symbol,Q,r[0],r[0]+Q,self.wall()))
            if bars and lane.authority(job):
                try:
                    self.store.record_owner_primary_batch(symbol,((MINUTE,()),(300_000,()),(Q,bars)),
                                                          lambda:lane.authority(job))
                except Refused:
                    self.wire.audit(job,'PERSIST_REJECTED','DIRECT_QUARTER_CANONICAL_REFUSED')
                    continue
                terminal=next((bar for bar in bars if bar.open_ms==job.end-Q),None)
                if terminal is not None and lane.authority(job):
                    self.last_terminal[symbol]=(candidate,job,terminal)
        now=self.wall()
        end=now//Q*Q
        deadline=getattr(bot,'_owned_original_cycle_deadline_ns',None)
        if type(deadline) is not int or self.mono()>=deadline:
            return
        for c in candidates:
            if self.mono()>=deadline:
                break
            start=due.get((c.pair,c.symbol,end))
            if (type(start) is not int or c.symbol in self.pending or self.mono()>=c.expires_ns
                    or not self._ranked(bot,c)):
                continue
            try:
                bot.policy.candles.market(bot,c.pair,c.symbol)
            except Refused:
                continue
            known={r[0] for r in self.store.db.execute(
                'SELECT open_ms FROM candle WHERE symbol=? AND width=? AND open_ms>=? '
                'AND open_ms<? AND received_ms<=?',(c.symbol,Q,start,end,now))}
            gaps=[t for t in range(start,end,Q)
                  if t not in known and not self.covers(c.symbol,Q,t,t+Q)
                  and not project_closed_minutes(self.store,c.symbol,Q,t,t+Q,now)
                  and not (t==end-Q and any(
                      not self.store.range(c.symbol,MINUTE,m,m+MINUTE,now)
                      and self.covers(c.symbol,MINUTE,m,m+MINUTE) for m in range(t,end,MINUTE)))]
            if not gaps:
                continue
            first=gaps[0]
            stop=first+Q
            for t in gaps[1:]:
                if t!=stop or stop-first>=495*Q:
                    break
                stop+=Q
            expires=min(end+60_000,now+max(0,(c.expires_ns-self.mono())//1_000_000))
            job=DirectQuarterJob(c.symbol,c.generation,end,first,stop,expires,token_hex(16))
            lane=self.wire.lane(lambda j,c=c,job=job:j is job and job.valid(self.wall())
                and self.mono()<c.expires_ns and self._ranked(bot,c))
            if lane.offer(job):
                self.pending[c.symbol]=(lane,job,c)
        self.wire.pump()
