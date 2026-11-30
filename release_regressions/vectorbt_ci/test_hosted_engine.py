"""Run real VectorBT with synthetic inputs. Never a C11 archival parity claim."""

from argparse import ArgumentParser
from importlib.metadata import version
import json
from math import isclose, nan, prod

import pandas as pd
import vectorbt as vbt


def test_fixture(mode, drop_exit=False):
    if version("vectorbt") != "1.2.0":
        raise AssertionError("VECTORBT_WRONG_ENGINE_VERSION")
    stress = mode == "stress"
    buy = [101.0 if stress else 100.0, 51.0 if stress else 50.0]
    sell = [109.0 if stress else 110.0, 54.0 if stress else 55.0]
    fee = 0.002 if stress else 0.001
    index = pd.date_range("2020-01-01", periods=4, freq="min", tz="UTC")
    size = pd.DataFrame([[2, 0], [0, 3], [-2, 0], [0, 0 if drop_exit else -3]], index=index)
    close = pd.DataFrame([[100, 50], [105, 50], [110, 52], [110, 55]], index=index)
    price = pd.DataFrame([[buy[0], nan], [nan, buy[1]], [sell[0], nan], [nan, sell[1]]], index=index)
    wallet = vbt.Portfolio.from_orders(
        close, size=size, price=price, fees=fee, direction="longonly",
        init_cash=1000.0, cash_sharing=True, group_by=True, freq="1min",
    )
    expected = [
        (0, 0, 0, 2.0, buy[0]),
        (1, 1, 0, 3.0, buy[1]),
        (2, 0, 1, 2.0, sell[0]),
        (3, 1, 1, 3.0, sell[1]),
    ]
    rows = wallet.orders.records_arr
    if len(rows) != len(expected):
        raise AssertionError(f"VECTORBT_ORDER_COUNT expected={len(expected)} actual={len(rows)}")
    expected_cash = 1000.0
    for row, want in zip(rows, expected, strict=True):
        actual = tuple(row[name].item() for name in ("idx", "col", "side", "size", "price"))
        if actual != want:
            raise AssertionError(f"VECTORBT_ORDER_MISMATCH expected={want} actual={actual}")
        gross = prod(want[3:])
        if not isclose(row["fees"].item(), gross * fee, abs_tol=1e-9):
            raise AssertionError(f"VECTORBT_FEE_MISMATCH at={want[0]}")
        expected_cash += gross * ((-1 if want[2] == 0 else 1) - fee)
    cash = wallet.cash().iloc[-1].item()
    if not isclose(cash, expected_cash, abs_tol=1e-9):
        raise AssertionError(f"VECTORBT_WALLET_CASH expected={expected_cash} actual={cash}")
    print(json.dumps({
        "scope": "SYNTHETIC_VECTORBT_ENGINE_SMOKE_NOT_C11_ARCHIVE_PARITY",
        "engine": "vectorbt==1.2.0", "case": mode, "orders": len(rows),
        "ending_wallet": cash, "expected_wallet": expected_cash,
    }, sort_keys=True))


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("mode", choices=("ideal", "stress"))
    parser.add_argument("--drop-exit", action="store_true")
    args = parser.parse_args()
    test_fixture(args.mode, args.drop_exit)
