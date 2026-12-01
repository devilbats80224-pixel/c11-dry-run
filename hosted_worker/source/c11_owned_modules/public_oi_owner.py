"""Parallel acquisition; exact receipts are drained only by the observer owner."""
from concurrent.futures import CancelledError, wait
from sqlite3 import OperationalError
from threading import get_ident

from public_oi_receipt import OiRange, OiReceipt


class PublicOiOwner:
    def __init__(self, *, executor, fetch, apply):
        self._owner = get_ident()
        self._executor = executor
        self._fetch = fetch
        self._apply = apply
        self._pending = {}
        self._closed = False

    def _check_owner(self):
        if get_ident() != self._owner:
            raise RuntimeError('C11_PUBLIC_OI_SINGLE_OWNER')

    @property
    def pending_count(self):
        self._check_owner()
        return len(self._pending)

    def offer(self, scopes):
        self._check_owner()
        if self._closed:
            return ()
        offered = []
        for scope in scopes:
            if type(scope) is not OiRange:
                raise ValueError('C11_PUBLIC_OI_OWNER_EXACT_SCOPE')
            scope.url()
            if scope not in self._pending:
                task = self._executor.submit(self._fetch, scope)
                self._pending[scope] = task
                offered.append(task)
        return tuple(offered)

    def drain(self):
        self._check_owner()
        applied = []
        for scope, task in tuple(self._pending.items()):
            if not task.done():
                continue
            try:
                receipt = task.result()
            except CancelledError:
                receipt = None
            except RuntimeError as error:
                # Shared venue budget refusal is pending evidence, not no signal.
                if error.args not in (('C11_PUBLIC_OI_IP_CLOCK_ROLLBACK',),
                                      ('C11_PUBLIC_OI_IP_WIRE_PAUSED',),
                                      ('C11_PUBLIC_OI_IP_RATE_EXHAUSTED',)):
                    raise
                receipt = None
            if type(receipt) is OiReceipt and receipt.scope == scope:
                try:
                    if self._apply(receipt) is True:
                        applied.append(scope)
                except OperationalError:
                    # Keep the fresh receipt for another owner cycle; don't
                    # restamp it or repeat the network request on a DB hiccup.
                    continue
            del self._pending[scope]
        return tuple(applied)

    def close(self):
        self._check_owner()
        self._closed = True
        tasks = tuple(self._pending.values())
        for task in tasks:
            task.cancel()
        wait(tasks)
        self._pending.clear()
