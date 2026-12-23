"""Drop-in reader/observer pair; call only within C11 PaperState's single writer."""
from contextlib import contextmanager
from pathlib import Path
import secrets
import time
from bridge_protocol import Refused,need
from docker_observer import (DockerObserver,CaptureBridge,FirstCaptureLeaseExpired,
                             NewCaptureGenerationPending,binding_for)
from docker_publication import Publication
from entry_feed import EntryFeed
from observer_rpc import ObserverClient

@contextmanager
def open_intake(mount_identity, generation_floor, publication_binding, *, wall=None, mono=None, initial_publication=None, use_local_initial=False):
    """All arguments are baked release pins, never environment or provider input."""
    need(binding_for(mount_identity)==publication_binding,'C11_DOCKER_RELEASE_PUBLICATION_BINDING')
    pub=Publication(Path('/oi20-docker-publication'),501,2000,generation_floor,wall,mono,
                    expected_mount=mount_identity,require_readonly=True)
    try:
        need(type(use_local_initial) is bool and (not use_local_initial or initial_publication is None),
             'C11_DOCKER_FIRST_DESCRIPTOR')
        if use_local_initial:
            pub.arm_local_initial_descriptor()
        if initial_publication is not None:
            pub.bind_first_descriptor(*initial_publication)
        obs=DockerObserver(Path('/c11-paper/docker-observer.sqlite'),publication_binding,
                           wall,mono,production=True)
        try:
            feed=None
            bridge=CaptureBridge(pub,obs,publication_binding,lambda:feed.classification)
            nonce=secrets.token_hex(16)
            bridge.send(dict(op='C11_PAPER_BRIDGE_V1',nonce=nonce))
            need(bridge.receive(2)==dict(nonce=nonce,binding=publication_binding),'C11_DOCKER_BRIDGE_BOOT')
            feed=EntryFeed(bridge,generation_floor)
            yield feed,ObserverClient(bridge,publication_binding,docked_current=True)
        finally:
            obs.close()
    finally:
        pub.close()


def first_supervisor_observation(feed, *, monotonic=time.monotonic, pause=time.sleep):
    """At most one new-generation capture for the ordinary consumed startup."""
    bridge=getattr(feed,'pipe',None)
    if type(bridge) is not CaptureBridge:
        return feed.read()
    need(bridge.initial_capture_retry_allowed is False and bridge.first_retry_after is None,
         'C11_DOCKER_INITIAL_CAPTURE_RETRY_SCOPE')
    bridge.initial_capture_retry_allowed=True
    try:
        return _first_observation(feed,bridge,monotonic,pause)
    finally:
        bridge.first_retry_after=None
        bridge.initial_capture_retry_allowed=False


def _first_observation(feed,bridge,monotonic,pause):
    try:
        return feed.read()
    except FirstCaptureLeaseExpired as expired:
        # Only the authentic Docker capture may authorize a startup wait; do
        # not feed expired rows, re-use a grant, or retry any other error.
        need(type(expired.generation) is int and expired.generation>=feed.generation_floor,
             'C11_DOCKER_INITIAL_CAPTURE_RETRY_SCOPE')
        bridge.first_retry_after=expired.generation
        deadline=monotonic()+65
        while monotonic()<deadline:
            try:
                rows=feed.read()
                need(monotonic()<deadline and feed.generation_floor>expired.generation,
                     'C11_DOCKER_INITIAL_CAPTURE_RETRY_EXPIRED')
                return rows
            except NewCaptureGenerationPending:
                pass
            except Refused as later:
                # An absent new frame may leave the old file mounted until
                # expiry. Malformed data and every other refusal are fatal.
                if type(later) is not Refused or not (str(later)=='C11_DOCKER_EXPIRED' or
                        str(later)=='C11_DOCKER_PUBLICATION_INVALID' and
                        type(later.__cause__) is Refused and str(later.__cause__)=='C11_DOCKER_EXPIRED'):
                    raise
            pause(min(1,max(0,deadline-monotonic())))
        raise Refused('C11_DOCKER_INITIAL_CAPTURE_RETRY_EXPIRED')
