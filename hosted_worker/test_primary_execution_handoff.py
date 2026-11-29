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
from c11_paper_recovery_runner import C11PaperRecoveryRunner
from runtime_facts import EntryClock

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
    authorized = [True]
    snapshot = {'scope': scope, 'valid_until_ms': E + 60_000, 'marker': object()}

    def read(owner, pair, candidate):
        reads.append((pair, candidate.generation))
        assert owner is bot and pair == PAIR
        return snapshot if hasattr(owner, '_c11_native_primary_handoff') else None

    def size(owner, pair, inputs, **clock):
        sizing_calls.append((owner, pair, inputs, clock))
        return 'NATIVE_SIZING'

    bot = object.__new__(PaperBot)
    bot.config = {'dry_run': True}
    bot.feed = N(candidate=lambda _: current[0])
    bot.observed_ranked = lambda row: authorized[0] and row is current[0]
    bot.native_paper_exchange = lambda: True
    bot.policy = N(primary_inputs=read, entry_facts=size)
    st = object.__new__(C11NativePaperCandidate)
    bot.strategy = st
    st.primary_inputs = bot.primary_inputs
    if mode == 'scoped-at-clock':
        st.capture_primary_clock = lambda pair, inputs: EntryClock(pair, E, 1.5, inputs['valid_until_ms'], True)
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
        if mode == 'below-original-threshold':
            current[0].ratio = Decimal('.19')
        if mode == 'replacement-not-authenticated':
            current[0] = renewed
            authorized[0] = False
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
            if mode == 'renewal-before-dispatch' and facts is not None:
                current[0] = renewed
                bot._entry_open_clock = EntryClock(PAIR,E,1.5,E+55_000,True)
                bot.strategy.entry_plan = N(decision_ms=E,quantity=2.)
                bot.exchange = N(_observed_paper_buy={'pair':PAIR,'rate':1.5,'expires_ms':E+55_000,
                    'depth':N(expires_ms=E+55_000,market_cost=lambda _:1.5)})
                with patch.object(C11PaperRecoveryRunner,'get_valid_enter_price_and_stake',
                                  return_value=(1.5,10.,5.)):
                    assert bot.get_valid_enter_price_and_stake(PAIR)==(1.5,10.,5.), (
                        'C11_AUTHORIZED_RANK_RENEWAL_VETOED_AT_NATIVE_EXECUTOR')
        finally:
            ADMISSION.reset(t)
    expected = mode in ('same','renewed','renewal-before-dispatch','scoped-at-clock')
    assert (facts == 'NATIVE_SIZING') is expected, (
        'C11_AUTHENTIC_POSITIVE_LOST_AFTER_CALLBACK', mode, 'expected', expected,
        'actual', facts, 'primary_market_reads', reads)
    assert actual == truth
    if expected:
        assert len(reads) == len(sizing_calls) == 1
        assert trace.get('primary_receipt_accepted') is True
        assert inputs['marker'] is snapshot['marker']
        assert inputs['valid_until_ms'] <= E + 55_000
        assert bot._entry_generation == (PAIR, first.generation if mode == "renewal-before-dispatch" else current[0].generation)
        if mode == 'scoped-at-clock':
            assert sizing_calls[0][3]['entry_clock'] == EntryClock(PAIR, E, 1.5, E+55_000, True)
    else:
        assert not sizing_calls


if __name__ == '__main__':
    for mode in ('same','renewed','renewal-before-dispatch','scoped-at-clock','no-signal','removed','below-original-threshold',
                 'replacement-not-authenticated','expired','prior-close','replaced-frame'):
        probe(mode)
    print('C11_PACKAGED_AUTHENTIC_POSITIVE_REACHES_NATIVE_SIZING_WITHOUT_REREAD')
