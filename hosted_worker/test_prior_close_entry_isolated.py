"""A prior positive must never consume the next close's acquisition inputs."""
from decimal import Decimal
from types import SimpleNamespace as N
from unittest.mock import patch

from compiled_candidate_factory import OriginalPlan
from entry_verdict_receipt import ADMISSION, ORDER_FACT, unavailable_order_fact
from c11_native_paper_runner import C11NativePaperRunner

Q = 900_000
E = 1795883400000
PAIR = "EXAMPLE/USDT:USDT"

def probe():
    now = [E + 3_135]
    cursor = [E - Q]
    reads = []
    row = N(pair=PAIR, symbol="EXAMPLEUSDT", generation=2, rank=1,
            ratio=Decimal(".24"), expires_ns=(E + 60_000) * 1_000_000, received_at=1)
    def current_entry_inputs(pair):
        # Original fallback recheck is tied to wall-clock E and can advance
        # its causal prefix before the optional owner offers terminal data.
        assert pair == PAIR
        reads.append(now[0] // Q * Q)
        cursor[0] = E
        unavailable_order_fact("ENTRY_FACTS_PRIMARY_RECHECK_UNAVAILABLE")
        return None, None

    bot = N(config={"dry_run": True, "stake_currency": "USDT"},
            native_paper_exchange=lambda: True, entry_inputs=current_entry_inputs,
            feed=N(latest_owner_observation=(row,)), observed_ranked=lambda r: r is row)
    plan = OriginalPlan(N(freqtrade=bot), lambda: now[0], lambda: now[0] * 1_000_000,
                        lambda *_: cursor[0])
    plan.warm_prepare = lambda *_: True

    def try_entry(signal_end):
        trace = {"pair": PAIR, "end": signal_end, "reason": None, "attempted": False}
        token = ADMISSION.set(trace)
        try:
            with patch("time.time_ns", side_effect=lambda: now[0] * 1_000_000):
                assert not C11NativePaperRunner.execute_entry(bot, PAIR, 10., enter_tag="c11_primary")
            assert trace["attempted"] is True
        finally:
            ADMISSION.reset(token)

    try_entry(E - Q)
    planned = plan(bot)
    assert reads == [] and planned is not None and len(planned[2]) == 1, (
        "C11_PRIOR_CLOSE_ORDER_RECHECK_CONSUMES_NEXT_CLOSE", reads, cursor[0],
        len(planned[2]) if planned is not None else None)
    task, scope, _ = planned[2][0]
    assert task.tf == "1m" and scope.end == E and scope.generation == row.generation
    try_entry(E)
    assert reads == [E], "CURRENT_CLOSE_ORDER_RECHECK_MUST_REMAIN_AVAILABLE"
    from standalone_policy import StandalonePolicy
    active_trace = {"pair": PAIR, "end": E - Q, "reason": None, "attempted": True}
    context = ADMISSION.set(active_trace)
    denied = [None]
    fact = ORDER_FACT.set(denied)
    try:
        with patch("time.time_ns", return_value=(E + 1) * 1_000_000):
            with patch("standalone_policy.native_primary_read") as native:
                assert StandalonePolicy.primary_inputs(N(), bot, PAIR, row) is None
                native.assert_not_called()
        assert denied == ["ENTRY_CACHED_SIGNAL_NOT_CURRENT"], ("C11_CROSS_BOUNDARY_FIRST_FACT_REASON_MISSING", denied)
    finally:
        ORDER_FACT.reset(fact)
        ADMISSION.reset(context)
    print("C11_PRIOR_SIGNAL_ISOLATED_CURRENT_CLOSE_RETURNS_TO_ORIGINAL_OWNER")

if __name__ == "__main__":
    probe()
