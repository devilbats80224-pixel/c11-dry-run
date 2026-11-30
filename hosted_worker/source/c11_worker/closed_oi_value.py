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


def decode_binance_oi_value(symbol, start, end, seen_at, raw):
    """Decode an already received Binance USD-M 5m JSON page.

    Caller supplies the actual receipt clock. Host, scope and transport
    attestation belong at the authorized fetch boundary, not in this codec.
    """
    import json

    def unique_fields(fields):
        out = {}
        for key, value in fields:
            if key in out:
                raise ValueError('C11_OI_USD_DUPLICATE_FIELD')
            out[key] = value
        return out

    def invalid_constant(_):
        raise ValueError('C11_OI_USD_JSON_CONSTANT')

    if (type(symbol) is not str or not 4 < len(symbol) <= 100 or not symbol.endswith('USDT')
            or not all(ch.isalnum() for ch in symbol)
            or any(type(t) is not int for t in (start,end,seen_at))
            or start <= 0 or start%FIVE or end%FIVE or end < start
            or end-start >= 500*FIVE or seen_at < start
            or type(raw) is not bytes or not 0 < len(raw) <= 262144):
        raise ValueError('C11_OI_USD_RECEIPT_SCOPE')
    try:
        rows = json.loads(raw,object_pairs_hook=unique_fields,parse_constant=invalid_constant)
    except (UnicodeError,RecursionError) as exc:
        raise ValueError('C11_OI_USD_RECEIPT_ENCODING') from exc
    if type(rows) is not list or len(rows) > 500:
        raise ValueError('C11_OI_USD_RESPONSE')
    facts = {}
    for row in rows:
        if type(row) is not dict or row.get('symbol') != symbol:
            raise ValueError('C11_OI_USD_RESPONSE_SYMBOL')
        stamp, value = row.get('timestamp'), row.get('sumOpenInterestValue')
        if (type(stamp) is not int or stamp%FIVE or not start <= stamp <= min(end,seen_at)
                or type(value) is not str or not 0 < len(value) <= 128):
            raise ValueError('C11_OI_USD_RESPONSE_POINT')
        try:
            amount = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError('C11_OI_USD_RESPONSE_VALUE') from exc
        if not amount.is_finite() or amount <= 0 or abs(amount.adjusted()) > 128:
            raise ValueError('C11_OI_USD_RESPONSE_VALUE')
        old = facts.setdefault(stamp,OiFact(symbol,stamp,seen_at,value))
        if Decimal(old.value) != amount:
            raise ValueError('C11_OI_USD_CONFLICTING_RESPONSE')
    return tuple(facts[t] for t in sorted(facts))
