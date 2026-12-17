"""Opt-in archive transport; never alters the protected direct archive module."""
from threading import Lock

from auto_cold_archive import Hold, Receipt
from cold_archive_identity import official_archive_url


class RelayArchiveHTTP:
    def __init__(self, wall, *, relay):
        if not callable(relay):
            raise ValueError("explicit public relay required")
        self.wall = wall
        self.relay = relay
        self.retry_lock = Lock()
        self.next_allowed_ms = 0

    def get(self, url, maximum, cancel):
        if not official_archive_url(url):
            raise Hold("AUTO_ARCHIVE_UNVERIFIED")
        with self.retry_lock:
            delay = max(0, self.next_allowed_ms - self.wall())
        if delay:
            raise Hold("AUTO_ARCHIVE_TRANSIENT", wait_ms=delay)
        if cancel.is_set():
            raise Hold("AUTO_ARCHIVE_CANCELLED")
        try:
            proof, body = self.relay("archive", url.removeprefix("https://data.binance.vision"))
        except ValueError as exc:
            raise Hold("AUTO_ARCHIVE_UNVERIFIED") from exc
        except OSError as exc:
            raise Hold("AUTO_ARCHIVE_TRANSIENT", wait_ms=30_000) from exc
        status = proof["status"]
        if status in (404, 410):
            raise Hold("AUTO_ARCHIVE_FILE_MISSING")
        if status in (408, 425, 429, 500, 502, 503, 504):
            retry = proof["headers"].get("retry-after", "")
            wait = int(retry) * 1000 if retry.isascii() and retry.isdecimal() and len(retry) <= 5 else 30_000
            with self.retry_lock:
                self.next_allowed_ms = max(self.next_allowed_ms, self.wall() + wait)
            raise Hold("AUTO_ARCHIVE_TRANSIENT", wait_ms=wait)
        if status != 200:
            raise Hold("AUTO_ARCHIVE_UNVERIFIED")
        if cancel.is_set():
            raise Hold("AUTO_ARCHIVE_CANCELLED")
        if len(body) > maximum:
            raise Hold("AUTO_ARCHIVE_BUDGET")
        return Receipt(body, self.wall())
