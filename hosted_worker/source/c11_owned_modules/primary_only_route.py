"""Use the existing entry primary without granting entry or making RPD optional."""
from dataclasses import dataclass
import re
from native_cold_minute_page import Q,M,PAGE

NW_WARM=260

def next_page(end,missing):
    if type(end) is not int or end%Q:return None
    if not missing or any(type(k) is not int or k%Q or not end-NW_WARM*Q<=k<end for k in missing):
        return None
    keys=set(missing)
    start=min(keys);stop=start+Q
    while stop in keys and stop-start<PAGE:stop+=Q
    return start,stop

def all_missing_pages(end,missing):
    """Partition only currently missing quarters, retaining the single-page bound."""
    left=set(missing)
    while left:
        page=next_page(end,left)
        if page is None:return
        yield page
        left.difference_update(range(*page,Q))

def outcome(status):
    if status=='NO_SIGNAL':return 'PRIMARY_NO_SIGNAL'
    if status=='NW15_PRIMARY_SIGNAL':return 'REQUIRES_ORIGINAL_RPD'
    return 'UNKNOWN'

@dataclass(frozen=True)
class PrimaryMinuteJob:
    symbol:str
    generation:int
    end:int
    expires:int
    start:int
    stop:int
    ticket:str
    exact_partial:bool=False
    @property
    def bootstrap(self):return self.exact_partial
    @property
    def n(self):return (self.stop-self.start)//M
    @property
    def weight(self):return 2 if self.n>=100 else 1
    def valid(self,now):
        return (type(now) is int and self.end<=now<self.expires<=self.end+M
            and self.end%Q==0 and type(self.exact_partial) is bool
            and ((self.start%M==self.stop%M==0
                  and (self.stop<=self.end-Q or self.end-Q<=self.start))
                 if self.exact_partial else self.start%Q==self.stop%Q==0)
            and self.end-NW_WARM*Q<=self.start<self.stop<=self.end
            and self.stop-self.start<=PAGE and self.generation>0
            and type(self.symbol) is str and self.symbol.endswith('USDT')
            and type(self.ticket) is str and bool(re.fullmatch('[0-9a-f]{32}',self.ticket)))
    def child(self):
        page=dict(symbol=self.symbol,start=self.start,stop=self.stop,count=self.n,width=M)
        if not self.exact_partial:
            return page|{'terminal_wire':True} if (self.start,self.stop)==(self.end-Q,self.end) else page
        if self.end-Q<=self.start and self.stop-self.start<Q:
            return page|{'bootstrap':True,'terminal_subset':True,'terminal_wire':True}
        return page|{'bootstrap':True}


def terminal_fragment(job):
    return (type(job) is PrimaryMinuteJob and job.exact_partial is True
            and job.end-Q<=job.start<job.stop<=job.end
            and job.stop-job.start<Q)


def sweep_missing_minute_ranges(start,stop,persisted,occupied):
    """Split a bounded authenticated gap span into actual unowned minutes."""
    if (type(start) is not int or type(stop) is not int
            or start<=0 or start%Q or stop%Q or not 0<stop-start<=PAGE):
        return
    have=set(persisted)
    begin=None
    for t in range(start,stop+M,M):
        missing=t<stop and t not in have and not any(a<=t<b for a,b in occupied)
        if missing and begin is None:
            begin=t
        elif not missing and begin is not None:
            yield begin,t
            begin=None


@dataclass(frozen=True)
class SweepMinuteJob:
    """Public candle data only, bound to a verified contiguous gap span."""
    symbol:str
    generation:int
    end:int
    listing:int
    origin:int
    gap:int
    start:int
    stop:int
    ticket:str
    gap_stop:int|None=None
    @property
    def span(self):return self.gap,(self.gap+Q if self.gap_stop is None else self.gap_stop)
    @property
    def n(self):return (self.stop-self.start)//M
    @property
    def weight(self):return 2 if self.n>=100 else 1
    @property
    def expires(self):return self.end+Q
    @property
    def bootstrap(self):return True  # exact-minute existing wire format and receipt
    def valid(self,now):
        left,right=self.span
        return (all(type(v) is int for v in
                    (now,self.generation,self.end,self.listing,self.origin,left,right,self.start,self.stop))
                and self.generation>0 and self.end<=now<self.expires
                and self.end%Q==self.origin%Q==left%Q==right%Q==0
                and self.start%M==self.stop%M==0
                and 0<self.listing<self.origin<=self.end
                and self.listing<=left<=self.start<self.stop<=right<=self.end-Q
                and right-left<=PAGE
                and type(self.symbol) is str and self.symbol.endswith('USDT')
                and type(self.ticket) is str and bool(re.fullmatch('[0-9a-f]{32}',self.ticket)))
    def child(self):
        return dict(symbol=self.symbol,start=self.start,stop=self.stop,count=self.n,width=M,bootstrap=True,sweep_subset=True)
