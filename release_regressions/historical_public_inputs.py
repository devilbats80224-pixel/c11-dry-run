"""Input boundary for historical CI; no signals, orders, or account data.

The caller must supply independently pinned public files.  A historical
availability proxy is not evidence of the runtime's original HTTP receipt.
"""
import csv
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
from io import BytesIO, TextIOWrapper
import zipfile
from collections.abc import Iterator

FIVE = 300_000
DAY = 86_400_000
WIDTHS = {'1m': 60_000, '5m': FIVE, '15m': 900_000, '1h': 3_600_000}


def _date_ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()) * 1000


def _amount(text: str, allow_zero: bool = False) -> Decimal:
    try:
        value = Decimal(text)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError('C11_HISTORY_INVALID_AMOUNT') from exc
    if not value.is_finite() or value < 0 or (not allow_zero and value == 0):
        raise ValueError('C11_HISTORY_INVALID_AMOUNT')
    return value


def _rows(blob: bytes, digest: str, stem: str) -> Iterator[dict[str, str]]:
    if sha256(blob).hexdigest() != digest:
        raise ValueError('C11_HISTORY_ARCHIVE_PIN_MISMATCH')
    with zipfile.ZipFile(BytesIO(blob)) as archive:
        names = archive.infolist()
        if len(names) != 1 or names[0].filename != stem + '.csv':
            raise ValueError('C11_HISTORY_ARCHIVE_MEMBER_MISMATCH')
        with archive.open(names[0]) as raw, TextIOWrapper(raw, encoding='utf-8', newline='') as f:
            yield from csv.DictReader(f)


def kline_day(blob: bytes, digest: str, symbol: str, interval: str, day: date):
    """Return exact closed market bars; check day, ordering and quote fields."""
    width = WIDTHS[interval]
    lo = _date_ms(day)
    last = lo - width
    for r in _rows(blob, digest, f'{symbol}-{interval}-{day.isoformat()}'):
        t = int(r['open_time'])
        if not lo <= t < lo + DAY or t <= last or t % width or int(r['close_time']) != t + width - 1:
            raise ValueError('C11_HISTORY_KLINE_CLOCK')
        o, h, l, c = [_amount(r[k]) for k in ('open', 'high', 'low', 'close')]
        if l > min(o, c) or h < max(o, c):
            raise ValueError('C11_HISTORY_KLINE_OHLC')
        last = t
        yield (t, t + width, o, h, l, c, _amount(r['volume'], True), _amount(r['quote_volume'], True))


def oi_day(blob: bytes, digest: str, symbol: str, day: date, *, quantity=False):
    """Read USD OI by default; quantity is a separate native exit input."""
    lo = _date_ms(day)
    values = {}
    for r in _rows(blob, digest, f'{symbol}-metrics-{day.isoformat()}'):
        t = int(datetime.strptime(r['create_time'], '%Y-%m-%d %H:%M:%S')
                .replace(tzinfo=timezone.utc).timestamp()) * 1000
        if r['symbol'] != symbol:
            raise ValueError('C11_HISTORY_OI_SYMBOL')
        if not lo <= t < lo + DAY or t % FIVE:
            raise ValueError('C11_HISTORY_OI_CLOCK')
        field = 'sum_open_interest' if quantity else 'sum_open_interest_value'
        value = _amount(r[field], True)
        if value > 0 and values.setdefault(t, value) != value:
            raise ValueError('C11_HISTORY_OI_CONFLICT')
    # Daily official ZIP row order is not chronological (including AKE).
    yield from sorted(values.items())


def oi_24h_ratio(values: dict[int, Decimal], decision_ms: int, as_of_ms: int):
    if decision_ms % FIVE or decision_ms > as_of_ms:
        raise ValueError('C11_HISTORY_OI_LOOKAHEAD_OR_OFF_GRID')
    # Preserve the benchmark's 5m visibility proxy. Missing is not false.
    prior = values.get(decision_ms - FIVE - DAY)
    current = values.get(decision_ms - FIVE)
    if prior is None or current is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 300
        return (current - prior) / prior
