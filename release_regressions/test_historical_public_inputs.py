"""Synthetic controls only; no private research or paper account records."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import zipfile

from historical_public_inputs import DAY, FIVE, kline_day, oi_24h_ratio, oi_day


def _archive(name, rows):
    out = BytesIO()
    with zipfile.ZipFile(out, 'w') as pack:
        pack.writestr(name + '.csv', rows)
    blob = out.getvalue()
    return blob, sha256(blob).hexdigest()


def _red(call, expected):
    try:
        list(call())
    except ValueError as exc:
        assert str(exc) == expected, (expected, str(exc))
    else:
        raise AssertionError(('C11_HISTORICAL_INPUT_EXPECTED_RED', expected))


def exercise():
    day = date(2025, 1, 1)
    symbol = 'FIXTUREUSDT'
    start = 1_735_689_600_000
    oi_name = f'{symbol}-metrics-{day}'
    metric = 'create_time,symbol,sum_open_interest,sum_open_interest_value\n'
    metric += f'2025-01-01 00:00:00,{symbol},12,125\n'
    data = _archive(oi_name, metric)
    assert list(oi_day(*data, symbol, day)) == [(start, Decimal(125))]
    _red(lambda: oi_day(data[0], '0' * 64, symbol, day), 'C11_HISTORY_ARCHIVE_PIN_MISMATCH')
    bad = _archive(oi_name, metric.replace(f',{symbol},', ',OTHERUSDT,'))
    _red(lambda: oi_day(*bad, symbol, day), 'C11_HISTORY_OI_SYMBOL')
    missing = _archive(oi_name, metric.replace(',125', ',0'))
    assert not list(oi_day(*missing, symbol, day))
    reverse = metric.splitlines()
    unordered = _archive(oi_name, reverse[0] + f'\n2025-01-01 00:05:00,{symbol},14,135\n' + reverse[1] + '\n')
    assert list(oi_day(*unordered, symbol, day)) == [(start, Decimal(125)), (start + FIVE, Decimal(135))]
    conflicted = _archive(oi_name, metric + f'2025-01-01 00:00:00,{symbol},12,126\n')
    _red(lambda: oi_day(*conflicted, symbol, day), 'C11_HISTORY_OI_CONFLICT')
    values = {start - DAY: Decimal(100), start: Decimal(125), start + FIVE: Decimal(700)}
    assert oi_24h_ratio(values, start + FIVE, start + FIVE) == Decimal('.25')
    assert oi_24h_ratio(values, start + 2 * FIVE, start + 2 * FIVE) is None
    _red(lambda: (oi_24h_ratio(values, start + FIVE, start),), 'C11_HISTORY_OI_LOOKAHEAD_OR_OFF_GRID')
    candle_name = f'{symbol}-1m-{day}'
    text = 'open_time,open,high,low,close,volume,close_time,quote_volume\n'
    text += f'{start},1,2,.8,1.25,52,{start+59_999},58\n'
    candle = _archive(candle_name, text)
    rows = list(kline_day(*candle, symbol, '1m', day))
    assert len(rows) == 1 and rows[0][:2] == (start, start + 60_000)
    assert rows[0][-1] == Decimal(58)
    wrong_time = _archive(candle_name, text.replace(str(start+59_999), str(start+60_000)))
    _red(lambda: kline_day(*wrong_time, symbol, '1m', day), 'C11_HISTORY_KLINE_CLOCK')
    print('C11_HISTORICAL_PUBLIC_INPUTS_SYNTHETIC_CONTROLS_PASS')
