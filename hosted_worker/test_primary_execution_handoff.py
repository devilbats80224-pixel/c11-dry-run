"""The native order must keep its already authenticated positive primary input."""
from datetime import datetime, timezone
from decimal import Decimal
import sys
from types import SimpleNamespace as N
from unittest.mock import patch

from pandas import DataFrame, to_datetime

sys.path.insert(0, "/opt/c11_worker/strategy")
from C11NativePaperCandidate import C11NativePaperCandidate
from C11OfflineAssemblyV2 import C11OfflineAssemblyV2
from c11_primary_decision_seam_v1.primary_seam import Scope
from entry_verdict_receipt import ADMISSION
from native_worker import PaperBot

E = 1795883400000
Q = 900_000
PAIR = "EXAMPLE/USDT:USDT"
SYMBOL = "EXAMPLEUSDT"


def probe(mode):
    now = [E + 8_498]
    reads = []
    sizing_calls = []
    scope = Scope(SYMBOL, E)
    stamp = datetime.fromtimestamp((E + 2_000) / 1_000, timezone.utc).isoformat()
    first = N(pair=PAIR, symbol=SYMBOL, generation=2, rank=3, ratio=Decimal(".24"),
              expires_ns=(E + 55_000) * 1_000_000, received_at=stamp)
    renewed = N(pair=PAIR, symbol=SYMBOL, generation=3, rank=4, ratio=Decimal(".25"),
                expires_ns=(E + 85_000) * 1_000_000, received_at=stamp)
    current = [first]
    snapshot = {'scope': scope, 'valid_until_ms': E + 60_000, 'marker': object()}

    def read(owner, pair, candidate):
        reads.append((pair, candidate.generation))
        assert owner is bot and pair == PAIR
        return snapshot if hasattr(owner, '_c11_native_primary_handoff') else None

    def size(owner, pair, inputs):
        sizing_calls.append((owner, pair, inputs))
        return 'NATIVE_SIZING'

    bot = N(config={'dry_run': True}, feed=N(candidate=lambda _: current[0]),
            observed_ranked=lambda row: row is current[0], native_paper_exchange=lambda: True,
            policy=N(primary_inputs=read, entry_facts=size))
    bot.primary_inputs = lambda pair: PaperBot.primary_inputs(bot, pair)
    st = object.__new__(C11NativePaperCandidate)
    bot.strategy = st
    st.primary_inputs = bot.primary_inputs
    st.preview_primary = lambda **_: N(state='NO_SIGNAL' if mode == 'no-signal' else 'PRIMARY_SIGNAL_ONLY')
    frame = DataFrame([{'date': to_datetime(E-Q, unit='ms', utc=True), 'open': 1.,
                        'high': 2.,'low': 1., 'close': 1.5, 'volume': 100.}])
    with patch("time.time_ns", side_effect=lambda: now[0]*1_000_000), \
            patch("time.monotonic_ns", side_effect=lambda: now[0]*1_000_000):
        bot._c11_native_primary_handoff = object()
        analyzed = st.populate_entry_trend(frame, {'pair': PAIR})
        del bot._c11_native_primary_handoff
        now[0] = E + 11_255
        if mode in ('renewed','expired'):
            current[0] = renewed
        if mode == 'removed':
            current[0] = None
        if mode == 'expired':
            now[0] = E + 55_000
        if mode == 'prior-close':
            now[0] = E + Q + 1
        if mode == 'replaced-frame':
            analyzed.loc[0,'close'] = 1.25
        positive = analyzed.iloc[0].enter_long == 1
        truth = ('long','c11_primary') if positive else (None, None)
        trace = {'pair':PAIR,'end':None,'reason':None,'attempted':False}
        t = ADMISSION.set(trace)
        try:
            with patch.object(C11OfflineAssemblyV2, 'get_entry_signal', return_value=truth):
                actual = st.get_entry_signal(PAIR, '15m', analyzed)
            facts, inputs = PaperBot.entry_inputs(bot, PAIR)
        finally:
            ADMISSION.reset(t)
    expected = mode in ('same','renewed')
    assert (facts == 'NATIVE_SIZING') is expected, (
        'C11_AUTHENTIC_POSITIVE_LOST_AFTER_CALLBACK', mode, 'expected', expected,
        'actual', facts, 'primary_market_reads', reads)
    assert actual == truth
    if expected:
        assert len(reads) == len(sizing_calls) == 1
        assert inputs['marker'] is snapshot['marker']
        assert inputs['valid_until_ms'] <= E + 55_000
        assert bot._entry_generation == (PAIR, current[0].generation)
    else:
        assert not sizing_calls


if __name__ == '__main__':
    for mode in ('same','renewed','no-signal','removed','expired','prior-close','replaced-frame'):
        probe(mode)
    print('C11_PACKAGED_AUTHENTIC_POSITIVE_REACHES_NATIVE_SIZING_WITHOUT_REREAD')
