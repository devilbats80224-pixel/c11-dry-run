"""Receive the same verified OI20 candidates as C11, and rotate Nautilus bars."""
import asyncio
import json
import sys
import time

from nautilus_trader.adapters.binance.websocket.client import BinanceWebSocketClient
from nautilus_trader.common.component import LiveClock


class Roster:
    def __init__(self):
        self.generation = 0
        self.expiry = 0
        self.latest = None
        self.live = set()
        # The capture is bounded to 300 seconds; preserve all adopted frames.
        self.history = []

    def update(self, frame, now):
        if frame.get("status") == "FRESH":
            gen, expires, symbols = (frame[k] for k in ("generation", "lease_until_ms", "symbols"))
            if (type(gen) is not int or type(expires) is not int or type(symbols) is not list
                    or any(type(s) is not str or not s.endswith("USDT") or not s.isalnum() for s in symbols)
                    or len(set(symbols)) != len(symbols)):
                raise ValueError("invalid publication frame")
            selected = frozenset(symbols)
            if gen >= self.generation and now < expires <= now + 60000:
                if gen == self.generation and self.latest != selected:
                    raise ValueError("same generation changed candidates")
                if gen > self.generation:
                    source = frame.get("source_received_ms")
                    if source is not None and (type(source) is not int or source <= 0 or source >= expires):
                        raise ValueError("invalid publication source timing")
                    self.history.append((gen, now, expires, selected, source))
                    self.generation, self.latest, self.expiry = gen, selected, expires
        # A source lease limits entry authority, not public background collection.
        # Keep watching the last roster until a genuinely new roster replaces it.
        wanted = set(self.latest or ())
        out = wanted - self.live, self.live - wanted
        self.live = wanted
        return out

    def _frame_at(self, timestamp):
        for frame in reversed(self.history):
            if frame[1] <= timestamp:
                return frame if timestamp < frame[2] else None
        return None

    def expected_at(self, close):
        frame = self._frame_at(close)
        return frame[3] if frame else frozenset()

    def candle_context(self, symbol, close, received):
        if type(close) is not int or type(received) is not int or received < close:
            return None
        at_close, at_receipt = self._frame_at(close), self._frame_at(received)
        valid_close = bool(at_close and symbol in at_close[3])
        valid_receipt = bool(at_receipt and symbol in at_receipt[3])
        # Late observation is NOT a strategy receipt or proof of eligibility.
        # In particular, a newer lease does not backdate to the old close.
        late = bool(not valid_close and valid_receipt and at_receipt[1] > close)
        observed = at_close if valid_close else at_receipt if late else None
        return {
            "close_generation": at_close[0] if valid_close else None,
            "lease_valid_at_receipt": valid_receipt,
            "late_observed_generation": at_receipt[0] if late else None,
            "source_received_ms": observed[4] if observed else None,
            "roster_adopted_ms": observed[1] if observed else None,
        }


def wall():
    return time.time_ns() // 1_000_000


def log(**row):
    print(json.dumps(row, sort_keys=True), flush=True)


async def run():
    state = Roster()
    counts = {"observed_roster_at_close": 0, "late_roster_closes": 0, "background_closes": 0, "duplicates": 0}
    actual_symbols = set()
    seen = set()
    generations = set()

    def on_message(raw):
        d = json.loads(raw)
        row = d.get("data", d).get("k", {})
        if row.get("x") is True and row.get("i") == "1m":
            symbol, opened = row.get("s"), row.get("t")
            if type(symbol) is not str:
                return
            if type(opened) is not int or opened % 60000:
                return
            close, received = opened + 60000, wall()
            context = state.candle_context(symbol, close, received)
            if context is None or (context["close_generation"] is None
                    and (symbol not in actual_symbols or symbol not in state.live)):
                return
            # A known final callback can still arrive while unsubscribing.
            key = symbol, opened
            if key in seen:
                counts["duplicates"] += 1
                return
            seen.add(key)
            kind = ("observed_roster_at_close" if context["close_generation"] is not None
                    else "late_roster_closes" if context["late_observed_generation"] is not None
                    else "background_closes")
            counts[kind] += 1
            log(event="candle_observed", symbol=row["s"], close_ms=close,
                received_ms=received, coverage=kind, **context)

    stream = BinanceWebSocketClient(LiveClock(), "wss://fstream.binance.com/market",
                                   on_message, None, asyncio.get_running_loop())
    reader = asyncio.StreamReader()
    await asyncio.get_running_loop().connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    try:
        while True:
            try:
                raw = await asyncio.wait_for(reader.readline(), 1.0)
                if not raw:
                    break
                frame = json.loads(raw)
            except TimeoutError:
                frame = {"status": "HELD"}
            add, drop = state.update(frame, wall())
            if drop or add or state.generation not in generations:
                # Change Nautilus stream membership, not the original publisher.
                for s in sorted(drop):
                    await asyncio.wait_for(stream.unsubscribe_bars(s, "1m"), 8)
                    actual_symbols.discard(s)
                for s in sorted(add):
                    await asyncio.wait_for(stream.subscribe_bars(s, "1m"), 8)
                    actual_symbols.add(s)
                if state.generation and wall() < state.expiry and actual_symbols == state.live:
                    generations.add(state.generation)
                    log(event="roster_applied", generation=state.generation,
                        subscribed=len(actual_symbols), added=len(add), removed=len(drop),
                        retained=len(actual_symbols - add))
    finally:
        await stream.disconnect()
    log(event="completed", applied_generations=len(generations), **counts)
    return int(len(generations) < 2 or counts["observed_roster_at_close"] == 0)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
