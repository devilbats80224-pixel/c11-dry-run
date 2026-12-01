"""Probe exact packaged NW5 and sweep admission without a synthetic publisher.

The frozen membership is a model. This harness intentionally never issues a
live rank, paper order, or historical fill. Absent authority is not NO_SIGNAL.
"""
from collections import Counter
from types import SimpleNamespace as N
import json
from pathlib import Path

from live_signal_evidence import RuntimeRouteEvidence
from nw5_entry import Nw5Evidence
from nov_sixteen_day_source_reader import stream

ROUTES=('c11_nw5','c11_supplement')
REASON='ORIGINAL_PUBLISHER_RANK_RECEIPT_UNAVAILABLE'

class NoHistoricalPublisher:
    def __init__(self,symbol):
        self.pair=symbol[:-4]+'/USDT:USDT'
        self.membership=N(symbol=symbol)
        self.access=[]
        self.feed=N(candidate=self.candidate)
        self.exchange=N(markets={self.pair:{'id':symbol}})
    def candidate(self,pair):
        if pair!=self.pair: raise AssertionError('C11_NOV_ROUTE_WRONG_PAIR')
        self.access.append('MODELED_MEMBERSHIP')
        return self.membership
    def observed_ranked(self,row):
        if row is not self.membership: raise AssertionError('C11_NOV_ROUTE_WRONG_MODELED_KEY')
        self.access.append('OBSERVED_AUTHORITY_ABSENT')
        return False
    @property
    def position_observer(self):
        raise AssertionError('C11_NOV_ROUTE_RANK_CHECK_NOT_FIRST')

class RouteAuthority:
    def __init__(self,sink):
        self.sink=sink
        self.nw5=Nw5Evidence()
        self.sweep=RuntimeRouteEvidence(None)
        self.rows=Counter()
    def minute(self,_s,_bar,*,preroll):
        # This phase never makes a strategy price claim. The reader still
        # validates the complete causal source and all seams.
        return None
    def close(self,end,roster):
        for s,endpoint in sorted(roster.items()):
            self.examine(s,end,endpoint)
    def examine(self,s,end,points):
        if points[0]!=end-300000 or points[2]!=points[0]-86400000:
            raise ValueError('C11_NOV_ROUTE_MODELED_OI_CLOCK')
        for route,call in zip(ROUTES,(self.nw5.read,self.sweep.sweep),strict=True):
            bot=NoHistoricalPublisher(s)
            evidence=call(bot,bot.pair,end+1000)
            if evidence is not None or bot.access!=['MODELED_MEMBERSHIP','OBSERVED_AUTHORITY_ABSENT']:
                raise AssertionError('C11_NOV_ROUTE_UNATTESTED_PUBLISHER_REACHED_STRATEGY')
            self.rows[route]+=1
            self.sink(dict(symbol=s,bar_E=end,route=route,terminal='UNAVAILABLE',reason=REASON,
                           authority_probe_calls=1,actual_strategy_offer_callbacks=0))

def run(source,output):
    from inspect import getfile
    if any(not Path(getfile(fn)).is_relative_to('/opt/c11_worker')
           for fn in (Nw5Evidence,RuntimeRouteEvidence)):
        raise ValueError('C11_NOV_PRODUCTION_ROUTE_NOT_PACKAGED')
    with output.open('x') as out:
        tester=RouteAuthority(lambda row:out.write(json.dumps(row,ensure_ascii=False,sort_keys=True)+'\n'))
        verified=stream(source,tester)
        if set(tester.rows)!=set(ROUTES) or set(tester.rows.values())!={45860}:
            raise ValueError('C11_NOV_ROUTE_SCOPE_DRIFT')
        print('C11_NOV_ROUTE_OBSERVED_AUTHORITY_UNAVAILABLE',json.dumps(dict(
              source=verified, rows=dict(tester.rows), executable_offers=0,
              strategy_evaluation='NOT_RUN',historical_rank_receipts=0),sort_keys=True))

if __name__=='__main__':
    import sys
    run(*map(Path,sys.argv[1:]))
