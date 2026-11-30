"""Owner-cycle planning for public USD OI; never generates a trade verdict."""
from concurrent.futures import ThreadPoolExecutor
from sqlite3 import OperationalError
from threading import Lock, get_ident

from oi_deficit import missing_oi_at
from closed_oi_value import FIVE
from public_oi_owner import PublicOiOwner
from public_oi_receipt import OiRange, apply_receipt, fetch_receipt


class PublicOiAcquisition:
    def __init__(self, *, store, lane, wall, monotonic, authorized, scope_update=None, executor=None):
        self.store, self.lane = store, lane
        self.wall, self.monotonic = wall, monotonic
        self.authorized = authorized
        self.owner = get_ident()
        self.scope_update, self.executor = scope_update, executor

    def _owner(self):
        if get_ident() != self.owner:
            raise RuntimeError('C11_PUBLIC_OI_CYCLE_OWNER')

    def deficit(self, symbol, decision, at):
        # Extend the local read horizon when the first missing point is
        # outside the pages already inspected. Do not request old pages
        # blindly or treat the page boundary as a known negative.
        oldest = decision
        facts = []
        while oldest > FIVE:
            end = oldest - FIVE
            oldest = max(FIVE, end - 499 * FIVE)
            facts.extend(self.store.usd_oi_as_of(symbol, oldest, end, at))
            missing = missing_oi_at(symbol, decision, at, facts)
            if not missing or min(missing) >= oldest:
                return missing
        return missing_oi_at(symbol, decision, at, facts)

    def cycle(self, candidates):
        self._owner()
        self.lane.drain()
        at = self.wall()
        decision = at // FIVE * FIVE
        batch = []
        leases = {}
        for row in candidates:
            if row.expires_ns <= self.monotonic() or not self.authorized(row):
                continue
            leases[row.symbol] = row.expires_ns
            try:
                for point in self.deficit(row.symbol, decision, at):
                    batch.append(OiRange(row.symbol, point, point))
            except (ValueError, OperationalError):
                # One symbol's malformed or temporarily unavailable
                # evidence cannot suppress unrelated candidates.
                continue
        if self.scope_update is not None:
            self.scope_update(leases)
        return self.lane.offer(batch) if batch else ()

    def close(self):
        self._owner()
        if self.scope_update is not None:
            self.scope_update({})
        try:
            self.lane.close()
        finally:
            if self.executor is not None:
                self.executor.shutdown(wait=True, cancel_futures=True)


def make_public_oi_acquisition(*,store,wall,monotonic,budget,authorized,protection_due,send=None):
    leases = {}
    lock = Lock()
    executor = ThreadPoolExecutor(thread_name_prefix='c11-public-oi')

    def update(next_leases):
        with lock:
            leases.clear()
            leases.update(next_leases)

    def fetch(scope):
        def allowed():
            with lock:
                return not protection_due() and monotonic() < leases.get(scope.symbol, 0)
        return fetch_receipt(scope, wall=wall, budget=budget, send=send, allowed=allowed)

    lane = PublicOiOwner(executor=executor, fetch=fetch,
                         apply=lambda receipt:apply_receipt(receipt,store=store))
    return PublicOiAcquisition(store=store, lane=lane, wall=wall, monotonic=monotonic,
                               authorized=authorized, scope_update=update, executor=executor)
