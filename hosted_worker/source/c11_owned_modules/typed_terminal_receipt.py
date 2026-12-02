"""Physical typed shared 1m receipt; carries market data, never strategy authority."""
from dataclasses import dataclass
from capture import digest, sanitize,sanitize_sweep_subset
from causal_bars import MINUTE, QUARTER
from native_minute_clock import admitted_closed_clock
from primary_only_route import PrimaryMinuteJob,terminal_fragment


@dataclass(frozen=True)
class TypedTerminalReceipt:
    job:PrimaryMinuteJob
    grant_ms:int
    wire_ms:int
    received_ms:int
    raw:tuple
    source_proof:str

    def __iter__(self):
        return iter((self.grant_ms,self.received_ms,self.raw))

    def matches(self,job,scope,now):
        return (self.job is job and terminal(job) and
                (job.symbol,job.generation,job.end)==(scope.symbol,scope.generation,scope.end)
                and now<scope.expires<=job.expires
                and job.symbol[:-4]+'/USDT:USDT'==scope.pair
                and self.grant_ms<=self.wire_ms<=self.received_ms
                and admitted_closed_clock(job.end,job.expires,self.wire_ms,self.received_ms,now,self.raw)
                and self.source_proof==_pin(job,self.grant_ms,self.wire_ms,self.received_ms,self.raw))


def terminal(job):
    return (type(job) is PrimaryMinuteJob and (job.start,job.stop)==(job.end-QUARTER,job.end))


def _pin(job,grant,wire,received,rows):
    return digest(('TYPED_SHARED_PUBLIC_1M',job.ticket,job.symbol,job.generation,job.end,
                   job.expires,job.start,job.stop,grant,wire,received,rows))


def received_terminal(job,token,message,grant,now,charged):
    # The caller already validated the private child envelope, exact tag,
    # metered GO, response HTTP status and width/quota header on the same lane.
    # A bare row list (or a wider retained cache) is not adoption evidence.
    if not terminal(job) or charged(token) is not True or token.ticket!=job.ticket:
        return None
    try:
        wire,received=message['wire_ms'],message['received']
        if (type(grant) is not int or type(wire) is not int or type(received) is not int
                or not job.end<=grant<=wire<=received<=now<job.expires
                or message['status']!=200):
            return None
        raw=tuple(map(tuple,sanitize(message['rows'],'1m',job.stop,15,wire)))
        if tuple(row[0] for row in raw)!=tuple(range(job.start,job.end,MINUTE)):
            return None
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return None
    return TypedTerminalReceipt(job,grant,wire,received,raw,_pin(job,grant,wire,received,raw))




@dataclass(frozen=True)
class TerminalFragmentReceipt:
    job:PrimaryMinuteJob
    grant_ms:int
    wire_ms:int
    received_ms:int
    raw:tuple
    source_proof:str

    def __iter__(self):
        return iter((self.grant_ms,self.received_ms,self.raw))

    def matches(self,job,scope,now):
        if (job is not self.job or not terminal_fragment(job)
                or not (job.end<=self.grant_ms<=self.wire_ms<=self.received_ms<=now<scope.expires<=job.expires)
                or (job.symbol,job.generation,job.end)!=(scope.symbol,scope.generation,scope.end)
                or job.symbol[:-4]+'/USDT:USDT'!=scope.pair
                or self.source_proof!=_pin(job,self.grant_ms,self.wire_ms,self.received_ms,self.raw)):
            return False
        try:
            return self.raw==tuple(map(tuple,sanitize_sweep_subset(
                list(map(list,self.raw)),job.start,job.stop,self.wire_ms)))
        except (ValueError,TypeError,ArithmeticError):
            return False


def received_fragment(job,token,message,grant,now,charged):
    if not terminal_fragment(job) or charged(token) is not True or token.ticket!=job.ticket:
        return None
    try:
        wire,received=message['wire_ms'],message['received']
        if (any(type(x) is not int for x in (grant,wire,received))
                or not job.end<=grant<=wire<=received<=now<job.expires or message['status']!=200):
            return None
        raw=tuple(map(tuple,sanitize_sweep_subset(message['rows'],job.start,job.stop,wire)))
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return None
    return TerminalFragmentReceipt(job,grant,wire,received,raw,_pin(job,grant,wire,received,raw))


def historical_page(job):
    return type(job) is PrimaryMinuteJob and job.start<job.stop<=job.end-QUARTER


@dataclass(frozen=True)
class HistoricalPageReceipt:
    """Metered historical closed minutes; cannot substitute terminal proof."""
    job:PrimaryMinuteJob
    grant_ms:int
    wire_ms:int
    received_ms:int
    raw:tuple

    def __iter__(self):
        return iter((self.grant_ms,self.received_ms,self.raw))

    def matches(self,job,scope,now):
        if (self.job is not job or not historical_page(job)
                or (job.symbol,job.generation,job.end,job.expires)!=
                   (scope.symbol,scope.generation,scope.end,scope.expires)
                or job.symbol[:-4]+'/USDT:USDT'!=scope.pair
                or not job.end<=self.grant_ms<=self.wire_ms<=self.received_ms<=now<scope.expires):
            return False
        try:
            return self.raw==_historical_rows(job,list(map(list,self.raw)),self.wire_ms)
        except (ValueError,TypeError,ArithmeticError):
            return False


def _historical_rows(job,rows,wire):
    raw=tuple(map(tuple,sanitize(rows,'1m',job.stop,job.n,wire,bootstrap=job.exact_partial)))
    if tuple(r[0] for r in raw)!=tuple(range(job.start,job.stop,MINUTE)):
        raise ValueError('HISTORICAL_PAGE_INTERVAL')
    return raw


def received_historical(job,token,message,grant,now,charged):
    if not historical_page(job) or charged(token) is not True or token.ticket!=job.ticket:
        return None
    try:
        wire,received=message['wire_ms'],message['received']
        if (type(grant) is not int or type(wire) is not int or type(received) is not int
                or not job.end<=grant<=wire<=received<=now<job.expires or message['status']!=200):
            return None
        return HistoricalPageReceipt(job,grant,wire,received,_historical_rows(job,message['rows'],wire))
    except (KeyError,TypeError,ValueError,ArithmeticError):
        return None


@dataclass(frozen=True)
class TerminalConstituentReceipt:
    fragments:tuple
    raw:tuple
    received_ms:int
    source_proof:str

    def matches_scope(self,scope,now):
        check=compose_terminal(self.fragments,scope,now)
        return check is not None and check==self


def compose_terminal(fragments,scope,now):
    # All present data must have its own physical constituent proof. One
    # unknown, stale/misattributed, or conflicted minute prevents a seal.
    proofs=tuple(fragments)
    if (not proofs or len(proofs)>QUARTER//MINUTE or any(type(p) is not TerminalFragmentReceipt
                                           or not p.matches(p.job,scope,now) for p in proofs)):
        return None
    if len({p.job.ticket for p in proofs})!=len(proofs):
        return None
    by_open={}
    for p in proofs:
        for row in p.raw:
            if row[0] in by_open and by_open[row[0]]!=row:
                return None
            by_open[row[0]]=row
    expected=tuple(range(scope.end-QUARTER,scope.end,MINUTE))
    if tuple(sorted(by_open))!=expected:
        return None
    raw=tuple(by_open[t] for t in expected)
    pin=digest(('AUTHENTICATED_TERMINAL_CONSTITUENTS',scope.pair,scope.symbol,scope.generation,
                scope.end,tuple(p.source_proof for p in proofs),raw))
    return TerminalConstituentReceipt(proofs,raw,max(p.received_ms for p in proofs),pin)
