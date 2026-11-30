"""Owner-cycle planning for public USD OI; never generates a trade verdict."""
from sqlite3 import OperationalError
from threading import get_ident

from oi_deficit import missing_oi_at
from closed_oi_value import FIVE
from public_oi_receipt import OiRange


class PublicOiAcquisition:
    def __init__(self, *, store, lane, wall, monotonic, authorized):
        self.store, self.lane = store, lane
        self.wall, self.monotonic = wall, monotonic
        self.authorized = authorized
        self.owner = get_ident()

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
        for row in candidates:
            if row.expires_ns <= self.monotonic() or not self.authorized(row):
                continue
            try:
                for point in self.deficit(row.symbol, decision, at):
                    batch.append(OiRange(row.symbol, point, point))
            except (ValueError, OperationalError):
                # One symbol's malformed or temporarily unavailable
                # evidence cannot suppress unrelated candidates.
                continue
        if batch:
            self.lane.offer(batch)

    def close(self):
        self._owner()
        self.lane.close()
