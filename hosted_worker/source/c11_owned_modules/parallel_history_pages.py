"""Owner-thread parallel transport book. Native forwarders share one rate meter."""
from threading import get_ident

class PendingHistoryPages:
    def __init__(self, make, authority, *, parallel_ranges=False, audit=None, receipt_authority=None, on_unreadable=None, retain_accepted=None, pre_go_denial=None):
        self.make, self.authority = make, authority
        self.owner = get_ident()
        self.parallel_ranges = parallel_ranges
        self.audit = audit
        self.receipt_authority = receipt_authority
        self.on_unreadable = on_unreadable
        self.retain_accepted = retain_accepted
        self.pre_go_denial = pre_go_denial
        self.pending = {}
        self.closed = False

    def _check_owner(self):
        if get_ident() != self.owner:
            raise RuntimeError('C11_HISTORY_WRONG_OWNER')

    def busy(self, symbol):
        if not self.parallel_ranges:
            return symbol in self.pending
        return any(key[0]==symbol for key in self.pending)

    def inflight_ranges(self, symbol):
        """Only suppress the exact ranges already submitted for this symbol."""
        self._check_owner()
        return tuple((job.start,job.stop) for job,_,_ in self.pending.values()
                     if job.symbol==symbol)

    def offer(self, job, fact):
        self._check_owner()
        symbol=fact.symbol
        key=(symbol,job.start,job.stop) if self.parallel_ranges else symbol
        if self.closed or job.symbol != symbol or key in self.pending:
            if self.audit is not None:
                self.audit(job,'SCHEDULE_REJECTED','PENDING_BOOK')
            return False
        if not self.authority(job, fact):
            if self.audit is not None:
                self.audit(job,'SCHEDULE_REJECTED','PENDING_AUTHORITY')
            return False
        lane = self.make(lambda page: page is job and self.authority(job, fact))
        if self.receipt_authority is not None and hasattr(lane,'receipt_authority'):
            lane.receipt_authority=lambda page,sent: page is job and self.receipt_authority(job,fact,sent)
        if self.pre_go_denial is not None and hasattr(lane,'pre_go_denial'):
            from typed_terminal_receipt import terminal
            if terminal(job):
                lane.pre_go_denial=lambda page: (self.pre_go_denial(job,fact) if page is job
                                                  else 'TERMINAL_FACT_IDENTITY_MISMATCH')
        kept = False
        try:
            if not lane.offer(job):
                return False
            self.pending[key] = (job, fact, lane)
            kept = True
            return True
        finally:
            if not kept:
                lane.close()

    def drain(self, complete, *, ready_only=False):
        self._check_owner()
        for key, (job, fact, lane) in tuple(self.pending.items()):
            if ready_only:
                take_ready=getattr(lane,'take_ready',None)
                result=take_ready() if callable(take_ready) else None
            else:
                result = lane.tick()
            if result is None:
                continue
            reply_job, payload = result
            del self.pending[key]
            lane.close()
            if reply_job is job and payload is not None:
                persistent=False
                if self.receipt_authority is not None:
                    if type(payload) is tuple and len(payload)==3:
                        persistent=self.receipt_authority(job,fact,payload[0])
                    elif type(payload) is not tuple:
                        from typed_terminal_receipt import HistoricalPageReceipt,TerminalFragmentReceipt,TypedTerminalReceipt
                        if type(payload) in (HistoricalPageReceipt,TerminalFragmentReceipt,TypedTerminalReceipt):
                            persistent=self.receipt_authority(job,fact,payload.grant_ms)
                if persistent or self.authority(job, fact):
                    complete(job, fact, payload)
                elif self.retain_accepted is not None and self.retain_accepted(job,fact,payload):
                    continue
                elif self.audit is not None:
                    self.audit(job,'PERSIST_REJECTED','DELIVERY_SCOPE_LOST')
            elif (reply_job is job and callable(self.on_unreadable)
                  and getattr(lane,'archive_retry_eligible',False) is True):
                self.on_unreadable(job,fact)

    def close(self):
        self._check_owner()
        self.closed = True
        for _, _, lane in self.pending.values():
            lane.close()
        self.pending.clear()
