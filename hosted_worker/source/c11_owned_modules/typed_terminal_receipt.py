"""Physical typed shared 1m receipt; carries market data, never strategy authority."""
from dataclasses import dataclass
from capture import digest, sanitize
from causal_bars import MINUTE, QUARTER
from native_minute_clock import admitted_closed_clock
from primary_only_route import PrimaryMinuteJob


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
