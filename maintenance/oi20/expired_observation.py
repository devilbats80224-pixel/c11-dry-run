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
