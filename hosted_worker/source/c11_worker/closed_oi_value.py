"""Point-in-time USD OI evidence; never an active order or rank authorization."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext

FIVE = 300_000
DAY = 86_400_000


@dataclass(frozen=True)
class OiFact:
    symbol: str
    period_end: int
    seen_at: int
    value: str


class ClosedOiValue:
    def __init__(self, symbol, as_of, facts):
        self.symbol, self.as_of = symbol, as_of
        values, conflicting = {}, set()
        if type(as_of) is int:
            for fact in facts:
                if (type(fact) is not OiFact or fact.symbol != symbol
                        or type(fact.period_end) is not int or type(fact.seen_at) is not int
                        or fact.period_end <= 0 or fact.period_end % FIVE
                        or not fact.period_end <= fact.seen_at <= as_of
                        or type(fact.value) is not str or len(fact.value) > 128):
                    continue
                try:
                    amount = Decimal(fact.value)
                except InvalidOperation:
                    continue
                if not amount.is_finite() or amount <= 0 or abs(amount.adjusted()) > 128:
                    continue
                value = values.setdefault(fact.period_end,amount)
                if value != amount:
                    conflicting.add(fact.period_end)
        self.values = {stamp:amount for stamp,amount in values.items() if stamp not in conflicting}

    def ratio(self, decision):
        """Original E−5m value against that point's 24h predecessor."""
        if type(decision) is not int or type(self.as_of) is not int or decision%FIVE or decision>self.as_of:
            return None
        value = self.values.get(decision-FIVE)
        previous = self.values.get(decision-FIVE-DAY)
        if value is None or previous is None:
            return None
        with localcontext() as ctx:
            ctx.prec=300
            return (value-previous)/previous

    def episode(self, decision):
        """Return first positive clock only when the contiguous onset is proved."""
        current = self.ratio(decision)
        if current is None or current < Decimal('.20'):
            return None
        while True:
            prior = self.ratio(decision-FIVE)
            if prior is None:
                return None
            if prior < Decimal('.20'):
                return decision
            decision -= FIVE
