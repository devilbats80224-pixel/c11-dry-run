"""Build-only native policy crossing; it does not create or authorize trade orders."""
from contextlib import contextmanager
from dataclasses import dataclass
from threading import get_ident
from entry_verdict_receipt import PRIMARY_READ_ATTEMPT, mark_primary

MINUTE=60_000

@dataclass(frozen=True)
class NativePrimaryEvidence:
    pair:str
    symbol:str
    generation:int
    end_ms:int
    owner_committed_ms:int
    expires_ms:int
    canonical_frame_sha256:str
    primary:tuple
    rpd_state:object

class NativePrimaryHandoff:
    def __init__(self, *, wall, original_scope, frame_sha, scoped_atr=None, scoped_candidate=None,
                 verified_ready_at=None, renewal_scope=None, scoped_warm=None, scoped_warm_feature=None):
        self.owner=get_ident()
        self.wall=wall
        self.original_scope=original_scope
        self.frame_sha=frame_sha
        self.active=None
        self.last_denial=None
        self.scoped_atr=scoped_atr
        self.scoped_candidate=scoped_candidate
        self.verified_ready_at=verified_ready_at
        self.renewal_scope=renewal_scope
        self.scoped_warm=scoped_warm
        self.scoped_warm_feature=scoped_warm_feature

    @contextmanager
    def committed(self,event):
        if get_ident()!=self.owner or self.active is not None:
            raise RuntimeError('PRIMARY_SINGLE_OWNER_SCOPE')
        if type(event) is not NativePrimaryEvidence:
            raise TypeError('NATIVE_PRIMARY_EVIDENCE_REQUIRED')
        self.active=event
        try:yield
        finally:self.active=None

    def validated_expiry(self,pair,candidate,end_ms):
        if self.resolve(pair,candidate,end_ms) is None:
            return None
        return self.active.expires_ms

    def entry_atr(self,pair,candidate,end_ms):
        if not callable(self.scoped_atr) or self.resolve(pair,candidate,end_ms) is None:return None
        return self.scoped_atr(pair,end_ms)

    def resolve(self, pair, candidate, end_ms):
        event=self.active
        self.last_denial=None
        def deny(reason):
            self.last_denial=reason
            return None
        if get_ident()!=self.owner or event is None:
            return deny('NATIVE_HANDOFF_NOT_ACTIVE')
        now=self.wall()
        if (event.pair,event.symbol,event.end_ms)!=(pair,candidate.symbol,end_ms):
            return deny('NATIVE_HANDOFF_IDENTITY_MISMATCH')
        if event.generation!=candidate.generation:
            return deny('NATIVE_HANDOFF_GENERATION_CHANGED')
        if not end_ms<=event.owner_committed_ms<=now<event.expires_ms:
            return deny('NATIVE_HANDOFF_EXPIRED')
        if not self.original_scope(candidate,event,now):
            return deny('NATIVE_HANDOFF_AUTHORITY_REFUSED')
        if event.expires_ms>end_ms+MINUTE:
            # Only an original owner can authenticate the complete durable
            # frame's readiness; a bare event or HTTP receipt is insufficient.
            if not callable(self.verified_ready_at):
                return deny('NATIVE_HANDOFF_READY_CLOCK_UNVERIFIED')
            ready_at=self.verified_ready_at(candidate,event,now)
            if (type(ready_at) is not int or not end_ms<=ready_at<=event.owner_committed_ms
                    or event.expires_ms>min(ready_at+MINUTE,end_ms+15*MINUTE)):
                return deny('NATIVE_HANDOFF_READY_CLOCK_UNVERIFIED')
        if self.frame_sha(pair,end_ms)!=event.canonical_frame_sha256:
            return deny('NATIVE_HANDOFF_FRAME_CHANGED')
        if type(event.primary) is not tuple or len(event.primary)!=3 or event.rpd_state is None:
            return deny('NATIVE_HANDOFF_DATA_INCOMPLETE')
        return event.primary,event.rpd_state


def native_primary_read(owner_hook, bot, policy, pair, candidate, end, errors, original_readiness):
    attempt=PRIMARY_READ_ATTEMPT.get()
    if owner_hook is None:
        if attempt is not None:attempt.append(None)  # A different input route was tried.
        return original_readiness(bot,policy,pair,candidate.symbol,end,errors)
    if type(owner_hook) is not NativePrimaryHandoff:
        if attempt is not None:attempt.append(None)
        return None,None
    bound=owner_hook.resolve(pair,candidate,end)
    if bound is None:
        mark_primary(owner_hook.last_denial)
    if attempt is not None:
        event,scope=owner_hook.active,owner_hook.renewal_scope
        safe_crossing=(bound is None and owner_hook.last_denial=='NATIVE_HANDOFF_GENERATION_CHANGED'
                       and type(event) is NativePrimaryEvidence and scope is not None
                       and (scope.pair,scope.symbol,scope.end,scope.generation)==
                           (pair,event.symbol,end,event.generation)
                       and type(candidate.generation) is int and candidate.generation>event.generation
                       and end<=event.owner_committed_ms<=owner_hook.wall()<event.expires_ms)
        attempt.append((event,scope,candidate.generation) if safe_crossing else None)
    # An active provisional route holds on uncertainty rather than falling
    # through to a known-incompatible incumbent primary cache.
    return bound if bound is not None else (None,None)
