"""Recheck active paper-only release authority without caching a response."""
from hashlib import sha256
from secrets import token_hex
from threading import get_ident

from binding import Hold
from standing_release_receipt import verify_current_release


class StandingReleaseGate:
    """Use only an independently authenticated policy transport and trust pins.

    The host launcher owns those bindings. This class is not a transport,
    does not accept caller-controlled trust enrollments, and does not start
    the worker. In deployment check once before startup and again immediately
    before consuming the native marker while its canonical writer is locked.
    """

    def __init__(self, ticket, signature, release_key, expected, policy_key, policy_exchange, now):
        self._ticket = ticket
        self._signature = signature
        self._release_key = release_key
        self._expected = dict(expected)
        self._policy_key = policy_key
        self._exchange = policy_exchange
        self._now = now
        self._thread = get_ident()

    @property
    def ticket_bytes(self):
        return self._ticket

    def assert_current(self):
        reason = 'C11_STANDING_RELEASE_NOT_CURRENT'
        if get_ident() != self._thread or type(self._ticket) is not bytes:
            raise Hold(reason)
        challenge = token_hex(32)
        digest = sha256(self._ticket).hexdigest()
        try:
            answer = self._exchange(challenge, digest)
            if type(answer) is not tuple or len(answer) != 2:
                raise Hold(reason)
            status, status_sig = answer
            if not verify_current_release(
                self._ticket, self._signature, self._release_key, self._expected,
                challenge, status, status_sig, self._policy_key, self._now(),
            ):
                raise Hold(reason)
        except (OSError, TypeError, ValueError) as exc:
            raise Hold(reason) from exc
