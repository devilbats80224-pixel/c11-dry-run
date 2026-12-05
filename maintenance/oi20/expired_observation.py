"""Keep a genuinely valid but expired provider page out of publication."""
import math


def evaluate_observation(broker, clock, original_evaluate, project, unavailable, lease_seconds):
    def read():
        frame = broker()
        if type(frame) is not dict or type(frame.get("status")) is not int or frame["status"] != 200 or "terminal" in frame:
            return frame
        start, received = frame.get("startedAt"), frame.get("receivedAt")
        if any(type(t) not in (int, float) or not math.isfinite(t) for t in (start, received)):
            return frame
        now = clock()
        if not (0 < start <= received <= now and received - start <= 16000 and now - received >= lease_seconds * 1000):
            return frame
        # Only the original parser can establish that this otherwise expired frame
        # was valid. An exception is handled by the original fail-closed evaluator.
        previous = project(frame, received)
        if previous.get("status") in ("FRESH_OBSERVATION", "DEGRADED_PARTIAL_OBSERVATION") and previous.get("terminal") is False and previous.get("rows"):
            return unavailable("BROKER_TIMEOUT")
        return frame

    return original_evaluate(read, clock)


def recover_confirmed_legacy_hold(state, publication, *, expected_attempt, expected_generation):
    """Return a copy for the one authorized legacy recovery; not an automatic reset."""
    provider = publication.get("provider_ingestion", {})
    if (
        type(expected_attempt) is not int or expected_attempt < 1
        or type(expected_generation) is not int or expected_generation < 1
        or state.get("terminal") is not True
        or type(state.get("seq")) is not int or state["seq"] != expected_attempt
        or type(publication.get("generation")) is not int or publication["generation"] != expected_generation
        or publication.get("observation_only") is not True
        or publication.get("entry_authorized") is not False
        or publication.get("orders_enabled") is not False
        or provider.get("status") != "BROKER_CONTRACT_REFUSED"
        or provider.get("terminal") is not True or provider.get("rows") != []
    ):
        raise ValueError("LEGACY_HOLD_NOT_CONFIRMED")
    # Preserve exact attempt and all pacing/reservation state. Never reset generation.
    return dict(state, terminal=False)
