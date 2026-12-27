"""Run only inside the pinned C11 image; reads the existing public OI20 volume."""
from datetime import datetime
import json
from pathlib import Path
import sys
import time

sys.path[:0] = ["/opt/c11_worker", "/opt/c11_worker/ports", "/opt/c11_owned_modules"]
from bridge_protocol import Refused
from docker_publication import Publication
from entry_feed import EntryFeed


class ResearchPipe:
    def __init__(self, source):
        self.source = source
        self.last = None

    def send(self, request):
        if request["op"] != "READ_C11_V2":
            raise ValueError("research pipe is read-only")
        self.last = self.source.response(request["nonce"])

    def receive(self, timeout):
        return self.last


def main():
    root = Path("/research-publication")
    a, b = root.stat(), (root / "published").stat()
    binding = a.st_dev, a.st_ino, b.st_dev, b.st_ino
    publisher = Publication(root, 501, 2000, 1, expected_mount=binding, require_readonly=True)
    pipe = ResearchPipe(publisher)
    feed = EntryFeed(pipe, generation_floor=1)
    try:
        seconds = int(sys.argv[1])
        if not 1 <= seconds <= 300:
            raise ValueError("bounded research capture only")
        stop = time.monotonic() + seconds
        last = None
        while time.monotonic() < stop:
            try:
                rows = feed.read()
                frame = pipe.last
                generation = frame["generation"]
                lease = int(datetime.fromisoformat(frame["lease_until"]).timestamp() * 1000)
                source_received = int(datetime.fromisoformat(frame["received_at"]).timestamp() * 1000)
                effective_left = min([frame["left_ms"], *[
                    max(0, (row.expires_ns - time.monotonic_ns()) // 1000000) for row in rows]])
                expiry = min(lease, time.time_ns() // 1000000 + effective_left)
                if generation != last:
                    print(json.dumps({"status":"FRESH", "generation":generation, "lease_until_ms":expiry,
                                      "source_received_ms":source_received,
                                      "symbols":[row.symbol for row in rows]}, ensure_ascii=False), flush=True)
                    last = generation
            except (Refused, OSError, ValueError) as e:
                # No stack traces/market payloads; consumer does not extend old lease.
                print(json.dumps({"status":"HELD", "kind":type(e).__name__}), flush=True)
            time.sleep(1)
    finally:
        publisher.close()


if __name__ == "__main__":
    main()
