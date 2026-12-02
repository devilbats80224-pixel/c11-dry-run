"""Reproduce the ordinary original-entry wire ABI, without exchange or orders.

This diagnostic confirms the existing constraint, not sparse-path acceptance.
Run with --assert-sparse to demand the unimplemented acceptance condition.
"""
from pathlib import Path
import sys

root = Path(__file__).parent
sys.path[:0] = [str(root/'source'/'c11_owned_modules'), str(root.parent/'native_ccxt_projection'), str(root/'source'/'c11_worker'), str(root/'source'/'c11_worker'/'ports')]

from coordinator import Ready, Scope, Ticket  # noqa: E402
from coverage_queue import Task  # noqa: E402
from native_shadow_queue import PrivateCCXTEndpoint  # noqa: E402
from primary_only_route import sweep_missing_minute_ranges  # noqa: E402

M = 60_000
Q = 15 * M
E = Q * 900
N = E + 2_000
G = 7
S = 'SYNTHUSDT'
x = Scope('SYNTH/USDT:USDT', S, G, E, E + 50_000)
a, b, c, d = (E-13*M, E-12*M, E-8*M, E-4*M)
known = set(range(E-Q, E, M)) - {a,b,c,d}
busy = ((c,c+M),)
planned = tuple(sweep_missing_minute_ranges(E-Q,E,known,busy))
assert planned == ((a,b+M),(d,d+M))

class FixtureEndpoint:
    apiKey = None
    secret = None
    calls = []
    last_response_headers = None

    def fapiPublicGetKlines(self, params):
        self.calls.append(params)
        return [[t,'100','101','99','100','10',t+M-1,'1000',1,'0','0','0']
                for t in range(params['startTime'],params['endTime']+1,M)]

broker = Ready(wall=lambda: N, authority=lambda scope, _: scope is x, original_store=None)
broker.reset(G,E)
assert broker.register(Ticket('first',x,'1m',N,15))
accepts_second = broker.register(Ticket('second',x,'1m',N,1))
api = FixtureEndpoint()
ep = PrivateCCXTEndpoint(api,lambda: N,lambda: 0)
reply = ep.fetch(Task(S,'1m',x.expires,N,E,1,G,minute_limit=15),'first')
assert reply.http == 200 and reply.task.generation == G
wire = tuple((p['startTime'],p['endTime']+1) for p in api.calls)
if '--assert-sparse' in sys.argv:
    assert wire == planned, ('C11_NATIVE_ORIGINAL_SPARSE_WIRES_REQUIRED',planned,wire)
else:
    assert wire == ((E-Q,E),)
    assert len(known.intersection(r[0] for r in reply.rows)) == 11
    assert c in {r[0] for r in reply.rows} and not accepts_second
    print('C11_NATIVE_ORIGINAL_ABI_CONFIRMED: one 15m-span 1m request; 11 stored + 1 in-flight duplicate; 2 disjoint needed ranges refused by ABI.')
