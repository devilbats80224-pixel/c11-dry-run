"""Offline research evidence adapter, not a trading signal or order gate.

The native implementation owns both convergence and deficit, never this module.
Historical mode is a counterfactual of timely, verified archive custody, not
proof that an exchange or local receiver had those bars at the original clock.
"""
from dataclasses import dataclass
from typing import Callable
from pathlib import Path
import hashlib
import sqlite3

QUARTER = 900_000
MINIMUM_ROWS = 701


@dataclass(frozen=True)
class Scope:
    symbol: str
    generation: str
    listing: int
    onset: int
    end: int
    asof: int


@dataclass(frozen=True)
class Quarter:
    symbol: str
    open_ms: int
    closed_ms: int
    received_ms: int | None
    # Exact archive hash/custody identifier, supplied by verified loader.
    source: str


@dataclass(frozen=True)
class Assessment:
    state: str
    deficit: tuple[int, int] | None
    events: tuple[int, ...] | None
    row_count: int


def required_clocks(scope):
    if (not scope.symbol or not scope.generation
            or any(type(x) is not int for x in (scope.listing, scope.onset, scope.end, scope.asof))
            or not 0 < scope.listing <= scope.onset <= scope.end <= scope.asof):
        raise ValueError("inconsistent scope")
    first = (scope.onset + QUARTER - 1) // QUARTER * QUARTER
    end = scope.end // QUARTER * QUARTER
    return tuple(range(first, end + QUARTER, QUARTER))


def minimum_window(scope):
    """Necessary minimum only. Native recurrence may demand older pages."""
    clocks = required_clocks(scope)
    if not clocks:
        return None
    # First required close must have at least 701 contiguous prior/inclusive
    # rows with index >=700; never claim a bar preceding actual listing.
    start = clocks[0] - MINIMUM_ROWS * QUARTER
    floor = (scope.listing + QUARTER - 1) // QUARTER * QUARTER
    return max(start, floor), clocks[-1]


class WarmupArchive:
    """Metadata-only dedup; no network, no writes, no implicit time travel."""
    def __init__(self, rows):
        self._rows = {}
        for row in rows:
            if (not row.symbol or not row.source
                    or type(row.open_ms) is not int or row.open_ms <= 0 or row.open_ms % QUARTER
                    or row.closed_ms != row.open_ms + QUARTER
                    or (row.received_ms is not None and
                        (type(row.received_ms) is not int or row.received_ms < row.closed_ms))):
                raise ValueError("invalid quarter custody")
            key = row.symbol, row.open_ms
            old = self._rows.get(key)
            if old is not None and old.source != row.source:
                raise ValueError("conflicting custody")
            # The same verified source may be observed more than once.
            if old is None or (row.received_ms is not None and
                               (old.received_ms is None or row.received_ms < old.received_ms)):
                self._rows[key] = row

    def has(self, symbol, open_ms, asof, mode):
        if mode not in {"actual", "historical"}:
            raise ValueError("mode")
        row = self._rows.get((symbol, open_ms))
        return bool(row and row.closed_ms <= asof and
                    (mode == "historical" or
                     (row.received_ms is not None and row.received_ms <= asof)))


def missing_minimum(scope, archive, mode):
    window = minimum_window(scope)
    if window is None:
        return ()
    start, end = window
    return tuple(t for t in range(start, end, QUARTER)
                 if not archive.has(scope.symbol, t, scope.asof, mode))


@dataclass(frozen=True)
class NativeBinding:
    scope: Scope
    mode: str
    source_sha256: str
    engine_sha256: str
    roster_visible_ms: int
    roster_expiry_ms: int


def _pin(path, expected):
    if (not isinstance(expected, str) or len(expected) != 64
            or any(c not in "0123456789abcdef" for c in expected)):
        raise ValueError("invalid source pin")
    path = Path(path).resolve(strict=True)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("source pin changed")
    return path


@dataclass(frozen=True)
class _BoundNativeReader:
    binding: NativeBinding
    source_path: Path
    engine_path: Path
    store: object
    proof: object
    seed: Callable
    deficit: Callable

    def check(self):
        b = self.binding
        sc = b.scope
        _pin(self.source_path, b.source_sha256)
        _pin(self.engine_path, b.engine_sha256)
        if (b.mode not in {"actual", "historical"}
                or type(b.roster_visible_ms) is not int or type(b.roster_expiry_ms) is not int
                or not 0 < b.roster_visible_ms <= sc.asof < b.roster_expiry_ms
                or self.proof.symbol != sc.symbol
                or type(self.proof.open_ms) is not int or type(self.proof.proven_at_ms) is not int
                or not 0 < self.proof.open_ms <= self.proof.proven_at_ms <= sc.asof
                or self.store.contract_segment(sc.symbol, sc.listing, sc.asof) != self.proof):
            raise ValueError("foreign or expired native evidence")
        # Native bars often have no symbol field. Validate the actual bound
        # store, proof, scope and queried symbol instead of inventing that field.
        if b.mode == "actual":
            db = getattr(self.store, "db", None)
            if not isinstance(db, sqlite3.Connection):
                raise ValueError("actual evidence requires pinned read-only SQLite custody")
            main = [r[2] for r in db.execute("PRAGMA database_list") if r[1] == "main"]
            if (len(main) != 1 or not main[0] or Path(main[0]).resolve() != self.source_path
                    or db.execute("PRAGMA query_only").fetchone() != (1,)):
                raise ValueError("actual evidence requires pinned read-only SQLite custody")


def bind_native(binding, *, source_path, engine_path, store, proof, seed, deficit):
    """Bind the externally reviewed native functions to a pinned source.

    The owner loader is responsible for reviewing the exact engine and the
    roster receipt; this is not a cryptographic trust boundary for arbitrary
    Python callables. Actual mode additionally requires the bound read-only
    SQLite file and proof, not a caller-provided boolean or archive metadata.
    """
    if type(binding) is not NativeBinding:
        raise ValueError("invalid native binding")
    required_clocks(binding.scope)
    reader = _BoundNativeReader(binding, _pin(source_path, binding.source_sha256),
                                _pin(engine_path, binding.engine_sha256), store, proof,
                                seed, deficit)
    reader.check()
    return reader


def assess(scope, reader, *, expected):
    """Only the same typed source, engine, generation, clock and mode may pass."""
    if (type(reader) is not _BoundNativeReader or type(expected) is not NativeBinding
            or reader.binding != expected or scope != expected.scope):
        raise ValueError("unbound or foreign native evidence")
    reader.check()
    required = required_clocks(scope)
    if not required:
        return Assessment("no-required-quarter", None, None, 0)
    args = dict(end=required[-1], as_of=scope.asof, required=required)
    rows, events = reader.seed(reader.store, scope.symbol, scope.listing, reader.proof, **args)
    mode = expected.mode
    floor = (scope.listing + QUARTER - 1) // QUARTER * QUARTER
    opens = tuple(r.open_ms for r in rows)
    if rows and (any(type(t) is not int or t < floor or t % QUARTER for t in opens)
                 or opens[-1] + QUARTER != required[-1]
                 or opens != tuple(range(opens[0], required[-1], QUARTER))
                 or any(hasattr(r, "symbol") and r.symbol != scope.symbol for r in rows)
                 or (mode == "actual" and any(
                     type(r.received_ms) is not int or not r.open_ms + QUARTER <= r.received_ms <= scope.asof
                     for r in rows))):
        raise ValueError("invalid native row evidence")
    if events is not None:
        if (not rows or required[0] - opens[0] < MINIMUM_ROWS * QUARTER
                or any(type(t) is not int or t not in required for t in events)
                or tuple(events) != tuple(sorted(set(events)))):
            raise ValueError("invalid native readiness evidence")
        reader.check()
        # The generic wrapper binds input and validates shape; it cannot attest
        # that caller-supplied functions executed the independently reviewed
        # native engine. Actual custody remains caller evidence, never an
        # independent native-readiness certification.
        return Assessment("actual-bound-caller-evidence" if mode == "actual" else
                          "historical-hypothesis-verified", None, tuple(events), len(rows))
    missing = reader.deficit(reader.store, scope.symbol, scope.listing, reader.proof, **args)
    if missing is not None:
        if (not isinstance(missing, tuple) or len(missing) != 2
                or any(type(t) is not int or t <= 0 or t % QUARTER for t in missing)
                or missing[0] < floor or missing[1] != missing[0] + QUARTER
                or missing[1] != (opens[0] if opens else required[-1])):
            raise ValueError("invalid native deficit evidence")
    reader.check()
    return Assessment("unknown-gap" if missing is not None else "unknown-convergence",
                      missing, None, len(rows))
