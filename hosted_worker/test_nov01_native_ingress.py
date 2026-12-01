"""Check chronological multi-symbol ingress on installed native candle storage."""
from causal_bars import CausalBars, ClosedBar, MINUTE
from nov01_native_ingress import LO, deliver


def main():
    # A synthetic second-symbol control, not historical market or order evidence.
    marker = (1.0, 2.0, 1.0, 2.0, 3.0, 4.0)
    first = ClosedBar(LO, LO + MINUTE, *marker)
    second = ClosedBar(LO + MINUTE, LO + 2 * MINUTE, *marker)
    store = CausalBars(':memory:')
    timeline = []
    native_record = store.record

    def record(symbol, width, rows):
        timeline.append((rows[0].received_ms, symbol))
        return native_record(symbol, width, rows)

    store.record = record
    try:
        found = deliver(store, {('TESTBUSDT', MINUTE): (second,),
                                ('TESTAUSDT', MINUTE): (second, first)})
        assert found == {('TESTAUSDT', MINUTE): 2, ('TESTBUSDT', MINUTE): 1}
        assert timeline == [(LO + MINUTE, 'TESTAUSDT'),
                            (LO + 2 * MINUTE, 'TESTAUSDT'),
                            (LO + 2 * MINUTE, 'TESTBUSDT')]
        assert not store.range('TESTBUSDT', MINUTE, LO, LO + MINUTE, LO + 2 * MINUTE)
        # The newly persisted bar must still be invisible at an earlier time.
        assert not store.range('TESTAUSDT', MINUTE, LO + MINUTE,
                               LO + 2 * MINUTE, LO + 2 * MINUTE - 1)
    finally:
        store.db.close()
    print('C11_NOV01_MULTISYMBOL_NATIVE_INGRESS_SYNTHETIC_CONTROL_PASS', flush=True)


if __name__ == '__main__':
    main()
