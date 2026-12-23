"""Internal policy witness broker mechanics, not a registered provider or transport.

Only a fixed owner appraiser may bind this object. Its trusted dependencies
must never be taken from a command, socket request, environment or worker.
A requester has exactly one input: its inert selected process challenge.
"""
from dataclasses import dataclass
from hashlib import sha256
import os
import re
import stat
from threading import Lock

from binding import Hold, canonical
from operational_selected_grant import (
    BOOT_FIELDS, INSTANCE_BINDINGS, INSTANCE_DOMAIN, INSTANCE_SCHEMA, verify, verify_boot,
    verify_private_instance, verify_role,
)

DENIED = 'C11_A1_SELECTED_POLICY_WITNESS_REFUSED'
_HEX = re.compile(r'[0-9a-f]{64}', re.ASCII)


@dataclass(frozen=True)
class SelectedInstanceObservation:
    """Authoritative fixed owner appraiser result, not a request schema."""
    host: str
    host_pid: int
    host_cgroup: str
    daemon: tuple
    pid_namespace: tuple
    net_namespace: tuple
    cgroup_namespace: tuple
    start_ticks: int

    def local(self):
        return {'pid_namespace': list(self.pid_namespace),
                'net_namespace': list(self.net_namespace),
                'cgroup_namespace': list(self.cgroup_namespace),
                'start_ticks': self.start_ticks}


def require_observation(x, expected_host, expected_daemon):
    if (type(x) is not SelectedInstanceObservation
            or type(x.host) is not str or not _HEX.fullmatch(x.host) or x.host != expected_host
            or type(x.host_pid) is not int or not 1 < x.host_pid < 2**31
            or type(x.host_cgroup) is not str or not x.host_cgroup.isascii()
            or not 0 < len(x.host_cgroup) <= 512
            or type(x.start_ticks) is not int or not 0 < x.start_ticks < 2**64
            or not all(
                type(pair) is tuple and len(pair) == 2
                and all(type(v) is int and 0 <= v < 2**64 for v in pair)
                and pair[1] > 0
                for pair in (x.daemon,x.pid_namespace,x.net_namespace,x.cgroup_namespace)
            )
            or x.daemon != expected_daemon):
        raise PermissionError(DENIED)


def durable_owner_claim(directory_fd, expected_directory, grant_sha):
    """Burn once on the root controller's verified, non-rollback directory.

    The fixed caller opens this directory from installed custody and holds
    its lease. It is not the paper ledger, a temp directory or a CLI path.
    A partially written marker remains a terminal burn.
    """
    try:
        current = os.fstat(directory_fd)
        if (type(grant_sha) is not str or not _HEX.fullmatch(grant_sha)
                or not stat.S_ISDIR(current.st_mode) or current.st_uid != 0
                or stat.S_IMODE(current.st_mode) != 0o700
                or (current.st_dev,current.st_ino) != expected_directory):
            raise PermissionError(DENIED)
        name = 'selected-policy-witness-used-'+grant_sha
        fd = os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                     0o400,dir_fd=directory_fd)
        try:
            data = canonical({'schema':'C11_A1_SELECTED_POLICY_WITNESS_CLAIM_V1','grant_sha':grant_sha})
            if os.write(fd,data) != len(data):
                raise PermissionError(DENIED)
            os.fsync(fd)
            os.fsync(directory_fd)
        finally:
            os.close(fd)
        return True
    except (OSError, TypeError, ValueError):
        raise PermissionError(DENIED) from None


class SelectedWitnessBroker:
    """The hosted proof may inject a fixture appraiser, never an installed CLI.

    appraise(challenge) must hold/reinspect the same PIDFD, actual daemon,
    canonical account writer reservation and the same authenticated peer.
    durable_claim(key) must write an exclusive fsynced owner receipt, refuse
    all existing claims, and never recycle one on error. Lease + lifetime
    checks in the owner caller are necessary independent of this broker.
    sign_owner_instance receives only the fixed generated domain and a
    cryptographically verified expected message, not arbitrary caller bytes.
    """
    def __init__(self, *, release_pin, policy_pin, grant_wire, grant_signature, expected,
                 role_wire, release_role_signature, policy_role_signature,
                 role_sha, boot_wire, boot_signature, expected_host, expected_daemon,
                 appraise, durable_claim, sign_owner_instance, clock_ms):
        self.release_pin, self.policy_pin = release_pin, policy_pin
        self.grant_wire, self.grant_signature = grant_wire, grant_signature
        self.expected = dict(expected)
        self.role_wire, self.release_role_signature = role_wire, release_role_signature
        self.policy_role_signature, self.role_sha = policy_role_signature, role_sha
        self.boot_wire, self.boot_signature = boot_wire, boot_signature
        self.expected_host = expected_host
        self.expected_daemon = tuple(expected_daemon)
        self.appraise, self.durable_claim = appraise, durable_claim
        self.sign_owner_instance, self.clock_ms = sign_owner_instance, clock_ms
        self._lock = Lock()
        self._attempted = False

    def issue(self, challenge):
        with self._lock:
            if self._attempted:
                raise PermissionError(DENIED)
            # Single bound candidate; even malformed requests cannot be retried
            # through this lifetime, nor can a fresh challenge replace a burn.
            self._attempted = True
        try:
            if type(challenge) is not str or not _HEX.fullmatch(challenge):
                raise PermissionError(DENIED)
            if (type(self.release_pin) is not bytes or len(self.release_pin) != 32
                    or type(self.policy_pin) is not bytes or len(self.policy_pin) != 32
                    or self.release_pin == self.policy_pin):
                raise PermissionError(DENIED)
            first = self.appraise(challenge)
            require_observation(first, self.expected_host, self.expected_daemon)
            def current():
                candidate = self.appraise(challenge)
                require_observation(candidate, self.expected_host, self.expected_daemon)
                if candidate != first:
                    raise PermissionError(DENIED)
                return candidate
            now = self.clock_ms()
            grant = verify(self.grant_wire, self.grant_signature, release_key=self.release_pin,
                           expected=self.expected, cgroup=first.host_cgroup, now=now)
            role = verify_role(self.role_wire, self.release_role_signature, public_key=self.release_pin,
                               approved_sha=self.role_sha, grant=grant, policy_key=self.policy_pin,
                               policy_signature=self.policy_role_signature)
            # Ensure exact native role bytes match, including strict JSON type identity.
            expected_role = canonical({k:grant[k] for k in role if k != 'schema'} | {'schema':role['schema']})
            grant_sha = sha256(self.grant_wire).hexdigest()
            boot = verify_boot(self.boot_wire, self.boot_signature, policy=self.policy_pin,
                               row=grant, grant_sha=grant_sha)
            expected_boot = canonical({k:grant[k] for k in BOOT_FIELDS}
                                      | {'schema':boot['schema'],'grant_sha':grant_sha})
            if (self.role_wire != expected_role or self.boot_wire != expected_boot
                    or challenge == grant['nonce']):
                raise PermissionError(DENIED)
            data = canonical({k:grant[k] for k in INSTANCE_BINDINGS} | first.local() | {
                'schema':INSTANCE_SCHEMA, 'host':first.host, 'host_pid':first.host_pid,
                'host_cgroup':first.host_cgroup, 'daemon':list(first.daemon), 'challenge':challenge,
                'grant_sha':grant_sha, 'issued_ms':now, 'expires_ms':min(now+30_000,grant['expires_ms']),
            })
            # Burn the selected grant independent of challenge substitution; one
            # witness per grant across broker restarts.
            current()
            if self.durable_claim(grant_sha) is not True:
                raise PermissionError(DENIED)
            current()
            fresh = self.clock_ms()
            if type(fresh) is not int or not now <= fresh < min(now+30_000,grant['expires_ms']):
                raise PermissionError(DENIED)
            signature = self.sign_owner_instance(INSTANCE_DOMAIN+data)
            actual = current()
            verify_private_instance(data, signature, policy=self.policy_pin, grant=grant,
                                    grant_sha=grant_sha, local=actual.local(), expected_host=self.expected_host,
                                    expected_daemon=list(self.expected_daemon), challenge=challenge, now=self.clock_ms())
            return data, signature
        except (Hold, ValueError, TypeError, OSError, KeyError, RecursionError):
            raise PermissionError(DENIED) from None
