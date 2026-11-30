"""Sealed warm candidate that lost an original pre-wire reservation.

Clock/headers/scope and price values are modeled. No claim of actual incident
budget, venue connectivity, strategy verdict, or executable order is made.
"""
from decimal import Decimal
from types import SimpleNamespace as N

from adapter import StrictInitialReadyAdapter
from capture import Capture
from causal_bars import CausalBars, ClosedBar, MINUTE, QUARTER
from compiled_candidate_factory import OriginalPlan
from coordinator import Ready
from dedicated_queue import WorkerOwnedPublicQueue
from native_primary_lane import NativePrimaryLane
from primary_only_route import PrimaryMinuteJob
from shared_native_budget import SharedNativeBudget
from unified_owner import UnifiedScheduler

E=1796077800000
G=710
P='READY/USDT:USDT'
S='READYUSDT'


class Host:
    def __init__(self, *, costs=(96,96), used=100):
        self.now=E+31_610
        seconds=lambda:self.now
        self.store=CausalBars(':memory:')
        def row(t):
            close=100+((t//QUARTER)%23)
            return ClosedBar(t,t+QUARTER,close,close+1,close-1,close,10,10*close)
        self.store.record(S,QUARTER,tuple(map(row,range(E-260*QUARTER,E-QUARTER,QUARTER))))
        self.fact=N(symbol=S,pair=P,generation=G,boundary=E,origin=E-400*QUARTER)
        ranked=N(symbol=S,pair=P,generation=G,rank=1,ratio=Decimal('.25'),
                 expires_ns=(E+60_000)*1_000_000,received_at=1)
        self.bot=N(config={'dry_run':True},policy=N(bars=self.store),
            feed=N(latest_owner_observation=(ranked,)),observed_ranked=lambda x:x is ranked,
            _owned_revisit_no_positions=False,_owned_revisit_protection_completed=True,
            _owned_revisit_reconciled=True)
        worker=N(freqtrade=self.bot)
        self.plan=OriginalPlan(worker,seconds,lambda:self.now*1_000_000,lambda *_:E-QUARTER)
        self.budget=SharedNativeBudget(seconds)
        self.budget.set_scope(G,E)
        self.budget.costs=costs
        if used is not None:self.budget.note_authoritative_ip_header(self.now,used,2400)
        self.original=[]
        self.executor=N(exclusive_parallelism=1,capture=Capture(E,seconds),
                        owned_proof_matches=lambda _job,payload:payload is not None)
        self.executor.submit_original_public=self.submit_original
        self.queue=WorkerOwnedPublicQueue(worker=worker,wall=seconds,authority=self.plan.current,
            protection_due=lambda:False,executor=self.executor,global_limiter=self.budget,
            handle_attested=lambda *_:True)
        adapter=StrictInitialReadyAdapter(Ready(wall=seconds,authority=self.plan.current,
                                                original_store=self.store),seconds,self.executor.capture)
        self.run=UnifiedScheduler(worker=worker,queue=self.queue,adapter=adapter,
            original_plan=self.plan,original_commit_and_decide=N(wants_multilane=lambda _:False),
            wall=seconds,epoch_authority=self.plan.epoch)
        self.run.nw_without_rpd=N(after_drained=lambda *_:None)  # unrelated no-checkpoint side path
        self.grants=[]
        self.sends=[]
        self.owner=N(run=self.run,worker=worker,store=self.store,pending=None,
                     tap=N(current=lambda f:f is self.fact),
                     minute_admission=N(cycle_headroom=lambda:True),check_store=lambda:None)
        self.lane=NativePrimaryLane(self.owner,self.make)
        self.run.isolated_history=N(primary_admission=self.lane,after_protection=lambda _:self.tick())
    def submit_original(self,job,token,claim):
        from concurrent.futures import Future
        self.original.append((job,token,claim))
        return Future()  # deliberately unwired pending or test explicitly invokes claim
    def make(self,authority):
        h=self
        class Lane:
            def offer(self,j):
                self.job=j
                self.token=h.budget.try_reserve_history(j,cold_current=authority)
                if self.token is None:return False
                h.grants.append(j)
                return True
            def tick(self):
                j=self.job
                if not authority(j) or not h.budget.claim_history_send(self.token,j,cold_current=authority):
                    return j,None
                h.sends.append(j)
                sent=h.now
                h.now+=5
                rows=[[t,'124','125','123','124','10',t+MINUTE-1,'1240',20,'3','372','0']
                      for t in range(j.start,j.stop,MINUTE)]
                return j,(sent,h.now,rows)
            def close(self):
                if self.token is not None:h.budget.release_if_never_sent(self.token)
        return Lane()
    def tick(self):
        self.lane.tick((self.fact,),lambda:True)
    def cycle(self):
        self.run.offer_after_protection(self.bot)
    def close(self):
        self.lane.close()
        self.store.db.close()


def missing_terminal_after_local_admission_refusal():
    h=Host()
    try:
        assert h.store.range(S,QUARTER,E-2*QUARTER,E-QUARTER,h.now)
        assert not h.store.range(S,MINUTE,E-QUARTER,E,h.now)
        h.cycle()
        assert h.queue.last_submit_status=='submit_rate'
        assert not h.original and not h.budget.sent
        assert len(h.grants)==1, (
            'C11_SQD_UNWIRED_READY_SCOPE_NEVER_RELEASED_TO_NATIVE_DATA expected=one_terminal_current_grant',
            'actual',len(h.grants),h.budget.last_reserve_status)
        j=h.grants[0]
        assert type(j) is PrimaryMinuteJob and (j.symbol,j.generation,j.start,j.stop,j.n)==(
            S,G,E-QUARTER,E,15)
        # Native budget actually approves the typed data, and the exact same
        # sealed native ingestion commits current prices atomically. Old OHLC
        # is not accepted as a substitute for the requested 15 rows.
        h.now+=5
        h.cycle()
        h.cycle()
        assert h.sends==[j] and h.grants==[j] and not h.original
        assert len(h.store.range(S,MINUTE,E-QUARTER,E,h.now))==15
        assert h.budget.history_costs==(1,1) and h.budget.costs==(97,97)
        print('C11_SQD_NATIVE_TERMINAL_DATA_ONLY_HANDOFF_ONCE',flush=True)
    finally:h.close()


def candidate_and_meter_negative_cases():
    # A trusted meter that has no physical room does not permit data even
    # when the direct local cap failed first. Pause/missing header/venue
    # reserve-only refusal never even yields a local-cap authority witness.
    for used,costs,paused,expect in ((None,(96,96),False,'submit_rate_header_missing'),
             (2400,(96,96),False,'HISTORY_BUDGET_REQUEST_COUNT'),
             (1200,(0,0),False,'HISTORY_BUDGET_IP_RESERVE'),
             (100,(96,96),True,'HISTORY_BUDGET_PAUSED')):
        h=Host(costs=costs,used=used)
        try:
            if paused:h.budget.optional_wire_fault(429,60_000)
            h.cycle()
            assert h.queue.last_direct_reason==expect, (
                'C11_SQD_DETAILED_DIRECT_REFUSAL_DIVERGENCE',expect,h.queue.last_direct_reason)
            assert not h.grants and not h.sends and not h.original and not h.budget.pending
            assert not h.store.range(S,MINUTE,E-QUARTER,E,h.now)
        finally:h.close()

    h=Host()
    try:
        h.run._offer_after_protection(h.bot)
        scope=h.plan.provisional_scope(P,E)
        assert scope is not None and h.run.unwired_terminal_history_current(h.fact,scope,h.now)
        for wrong in (N(**(vars(h.fact)|{'pair':'OTHER/USDT:USDT'})),
                      N(**(vars(h.fact)|{'symbol':'OTHERUSDT'})),
                      N(**(vars(h.fact)|{'generation':G+1})),
                      N(**(vars(h.fact)|{'boundary':E+QUARTER}))):
            assert not h.run.unwired_terminal_history_current(wrong,scope,h.now)
        h.now=E+60_000
        h.tick()
        assert not h.run.unwired_terminal_history_current(h.fact,scope,h.now)
        assert not h.grants and not h.budget.pending
    finally:h.close()
    print('C11_SQD_EXACT_AUTHORITY_HEADER_IP_BACKOFF_AND_SCOPE_GUARDS',flush=True)


def original_owner_never_duplicated_and_data_uses_only_real_headroom():
    h=Host(costs=(0,0))
    try:
        h.cycle()
        assert len(h.original)==1 and not h.grants and len(h.queue.inflight)==1
        job,token,claim=h.original[0]
        assert h.budget.pending[job.ticket] is token and not h.budget.sent
        assert claim() and h.budget.sent[job.ticket] is token
        # The old original owner's issued receipt may fail or arrive late;
        # removing its pending entry still cannot authorize a second wire.
        (_,future,_)=h.queue.inflight[job.ticket]
        future.set_result(None)
        h.budget.costs=(96,96)
        h.cycle()
        h.cycle()
        assert not h.queue.inflight and not h.grants and not h.sends
        assert h.budget.sent[job.ticket] is token
    finally:h.close()

    # Existing actual venue headroom is consumed by another pending typed
    # reservation first; when that unsent reservation is truly released,
    # the original preclaim no longer blocks this exact terminal refill.
    h=Host(used=2303)
    unrelated=PrimaryMinuteJob('OTHERUSDT',G,E,E+60_000,E-QUARTER,E,'f'*32)
    token=h.budget.try_reserve_history(unrelated)
    try:
        assert token is not None
        h.cycle()
        assert h.budget.last_history_hold=='HISTORY_BUDGET_IP_RESERVE'
        assert not h.grants and not h.budget.sent
        h.budget.release_if_never_sent(token)
        h.cycle()
        assert len(h.grants)==1 and not h.budget.sent
        h.cycle()
        assert h.grants==h.sends and len(h.sends)==1
    finally:h.close()

    # A real header change between accepted reservation and physical GO
    # must be rechecked. An uncertain issued fallback does not duplicate.
    h=Host()
    try:
        h.cycle()
        assert len(h.grants)==1 and not h.budget.sent
        h.budget.note_authoritative_ip_header(h.now,2400,2400)
        h.cycle()
        h.cycle()
        assert len(h.grants)==1 and not h.budget.pending and not h.sends and not h.original
        assert not h.store.range(S,MINUTE,E-QUARTER,E,h.now)
    finally:h.close()
    print('C11_SQD_NATIVE_OR_DATA_SINGLE_OWNER_REAL_HEADROOM_ONLY',flush=True)


if __name__=='__main__':
    missing_terminal_after_local_admission_refusal()
    candidate_and_meter_negative_cases()
    original_owner_never_duplicated_and_data_uses_only_real_headroom()
