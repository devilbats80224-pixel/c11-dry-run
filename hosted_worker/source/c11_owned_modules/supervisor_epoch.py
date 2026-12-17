"""Once-installed Linux paper supervisor authority; no per-epoch signature.

A sealed, approved runtime pins an installation profile. Its administrator's
private read-only OCI control mount carries a short-lived nonsecret permit.
That is a host-authority delegation, not authority from a caller, model,
paper account, environment, or venue. Disabled builds have no install pin.
"""
from dataclasses import dataclass,field,replace
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import time

from binding import Hold, canonical, load

MOUNT = "/run/c11-paper-supervisor"
INSTALLATION = "/opt/c11_owned_modules"
MARKER = "c11-supervisor-fresh.consumed"
DENIED = "C11_SUPERVISOR_PAPER_REFUSED"
HANDOFF_COOKIE=object()
HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)
PROOF_SCOPE = dict(mode="FRESH_PAPER_EPOCH_V1",dry_run=True,wallet_usdt=1000)

@dataclass(frozen=True)
class Permit:
    install_sha: str
    grant_sha: str
    manifest: str
    catalog: str
    issued_ms: int
    expires_ms: int
    epoch: str
    publication: tuple
    volume: tuple
    ledger: tuple
    archive: tuple
    writer: tuple
    floor: int
    publication_binding: str
    successor: tuple | None = None
    constructor_continuation: bool = False
    _provenance: object=field(default=None,repr=False,compare=False)

    def scope(self):
        return PROOF_SCOPE | dict(ledger_identity=self.ledger,archive_identity=self.archive,
                                  lock_identity=self.writer)


def _exact_int(n):
    return type(n) is int and 0<n<2**64


def _identity(value, size):
    return type(value) is list and len(value)==size and all(_exact_int(n) for n in value)


def verify_permit(profile, profile_bytes, pin, grant, grant_bytes, *, manifest, catalog, now,
                  require_current=True):
    if not (
        type(pin) is str and HEX.fullmatch(pin) and sha256(profile_bytes).hexdigest()==pin
        and canonical(profile)==profile_bytes and canonical(grant)==grant_bytes
        and set(profile)=={"schema","installation_id","manifest","catalog","public_mount","paper_only"}
        and profile["schema"]=="C11_SUPERVISOR_INSTALL_V1" and profile["paper_only"] is True
        and type(profile["installation_id"]) is str and HEX.fullmatch(profile["installation_id"])
        and (profile["manifest"],profile["catalog"])==(manifest,catalog)
        and all(type(value) is str and HEX.fullmatch(value) for value in (manifest,catalog))
        and _identity(profile["public_mount"],4)
        and set(grant)=={"schema","install_sha","epoch","issued_ms","expires_ms","state_volume",
                        "ledger","archive","writer","generation_floor"} | set(PROOF_SCOPE)
                         | ({"successor"} if "successor" in grant else set())
        and grant["schema"]=="C11_SUPERVISOR_PURE_EPOCH_V1" and grant["install_sha"]==pin
        and type(grant["epoch"]) is str and HEX.fullmatch(grant["epoch"])
        and all(type(grant[key]) is type(value) and grant[key]==value for key,value in PROOF_SCOPE.items())
        and all(_identity(grant[key],2) for key in ("state_volume","ledger","archive","writer"))
        and len({tuple(grant[k]) for k in ("state_volume","ledger","archive","writer")})==4
        and all(grant[key][0]==grant["state_volume"][0] for key in ("ledger","archive","writer"))
        and _exact_int(grant["issued_ms"]) and _exact_int(grant["expires_ms"])
        and 0<grant["expires_ms"]-grant["issued_ms"]<=60_000
        and (not require_current or grant["issued_ms"]<=now<grant["expires_ms"])
        and _exact_int(grant["generation_floor"]) and grant["generation_floor"]<2**53
    ):
        raise Hold(DENIED)
    successor = grant.get("successor")
    if "successor" in grant and not (
        type(successor) is dict
        and (set(successor)=={"grant","marker","container","status"}
             or (set(successor)=={"grant","marker","container","status","constructor"}
                 and successor["constructor"] is True))
        and all(type(successor[k]) is str and HEX.fullmatch(successor[k])
                for k in ("grant","marker","container","status"))
        and len({successor[k] for k in ("grant","marker","container","status")})==4
    ):
        raise Hold(DENIED)
    from docker_observer import binding_for
    public=tuple(profile["public_mount"])
    return Permit(pin,sha256(grant_bytes).hexdigest(),manifest,catalog,grant["issued_ms"],
                  grant["expires_ms"],grant["epoch"],public,tuple(grant["state_volume"]),
                  tuple(grant["ledger"]),tuple(grant["archive"]),tuple(grant["writer"]),
                  grant["generation_floor"],binding_for(public),
                  tuple(successor[k] for k in ("grant","marker","container","status")) if successor else None,
                  constructor_continuation=bool(successor and successor.get("constructor") is True))


def read_current(*, require_current=True):
    from release_stage import _read_standing_record
    import stage_pin
    trust=getattr(stage_pin,"SUPERVISOR_TRUST_SHA",None)
    if stage_pin.AUTH_SHA is not None or type(trust) is not str:
        raise Hold(DENIED)
    rows=[row.split(" - ",1)[0].split() for row in Path("/proc/self/mountinfo").read_text().splitlines()]
    chosen=[row for row in rows if len(row)>5 and row[4]==MOUNT]
    if (len(chosen)!=1 or not {"ro","nosuid","nodev","noexec"}<=set(chosen[0][5].split(","))
            or any(len(row)>5 and row[4].startswith(MOUNT+"/") for row in rows)):
        raise Hold(DENIED)
    profile,raw=_read_standing_record(INSTALLATION,"paper_supervisor_install.json",4096,must_be_root=True)
    grant,grant_raw=_read_standing_record(MOUNT,"epoch.json",4096,must_be_root=True)
    permit=verify_permit(profile,raw,trust,grant,grant_raw,manifest=stage_pin.RUNTIME_SHA,
                         catalog=stage_pin.CATALOG_SHA,now=time.time_ns()//1_000_000,require_current=require_current)
    if permit.successor:
        previous_grant, _, _, prior_status = permit.successor
        old,raw_old=_read_standing_record(MOUNT,"prior-consumed-grant.json",4096,must_be_root=True)
        status,raw_status=_read_standing_record(MOUNT,"prior-startup-status.json",2048,must_be_root=True)
        old_profile, old_profile_raw=_read_standing_record(MOUNT,"prior-installed-profile.json",4096,must_be_root=True)
        prior=verify_permit(old_profile,old_profile_raw,sha256(old_profile_raw).hexdigest(),
                           old,raw_old,manifest=old_profile["manifest"],catalog=old_profile["catalog"],
                           now=time.time_ns()//1_000_000,require_current=False)
        if not (all(old_profile[key]==profile[key] for key in (
                    "installation_id","catalog","public_mount","paper_only"))
                and (prior.successor is not None)==permit.constructor_continuation
                and prior.constructor_continuation is False and prior.grant_sha==previous_grant
                and prior.expires_ms<=permit.issued_ms and prior.epoch!=permit.epoch
                and (prior.volume,prior.ledger,prior.archive,prior.writer)==(
                     permit.volume,permit.ledger,permit.archive,permit.writer)
                and sha256(raw_status).hexdigest()==prior_status
                and set(status)=={"phase","code","wall_ms"} and status["phase"]=="REFUSED"
                and status["code"]=="OTHER_STARTUP_ERROR"
                and type(status["wall_ms"]) is int and prior.issued_ms<=status["wall_ms"]<permit.issued_ms):
            raise Hold(DENIED)
        if permit.constructor_continuation:
            oldest, raw_oldest = _read_standing_record(MOUNT,"original-consumed-grant.json",4096,must_be_root=True)
            original_profile, raw_original_profile = _read_standing_record(
                MOUNT,"original-installed-profile.json",4096,must_be_root=True)
            original_status, raw_original_status = _read_standing_record(
                MOUNT,"original-startup-status.json",2048,must_be_root=True)
            original = verify_permit(original_profile,raw_original_profile,sha256(raw_original_profile).hexdigest(),
                                     oldest,raw_oldest,manifest=original_profile["manifest"],
                                     catalog=original_profile["catalog"],now=permit.issued_ms,require_current=False)
            if not (all(original_profile[key]==profile[key] for key in
                        ("installation_id","catalog","public_mount","paper_only"))
                    and original.successor is None and original.grant_sha==prior.successor[0]
                    and original.expires_ms<=prior.issued_ms
                    and len({original.epoch,prior.epoch,permit.epoch})==3
                    and (original.volume,original.ledger,original.archive,original.writer)==(
                         permit.volume,permit.ledger,permit.archive,permit.writer)
                    and sha256(raw_original_status).hexdigest()==prior.successor[3]
                    and set(original_status)=={"phase","code","wall_ms"}
                    and original_status["phase"]=="REFUSED" and original_status["code"]=="OTHER_STARTUP_ERROR"
                    and type(original_status["wall_ms"]) is int
                    and original.issued_ms<=original_status["wall_ms"]<prior.issued_ms):
                raise Hold(DENIED)
            original_ticks = with_private_marker(original, prior)
            prior_ticks = with_private_marker(prior, permit)
            if original_ticks==prior_ticks:
                raise Hold(DENIED)
        else:
            with_private_marker(prior, permit)
    return replace(permit,_provenance=HANDOFF_COOKIE)


def check_objects(permit):
    from outer_seed_lock import ROOT,LEDGER,LOCK,private_identity
    from startup_status import ARCHIVE
    root=ROOT.lstat()
    if not stat.S_ISDIR(root.st_mode) or (root.st_dev,root.st_ino)!=permit.volume:
        raise Hold(DENIED)
    if any(private_identity(p)!=expected for p,expected in (
        (LEDGER,permit.ledger),(LOCK,permit.writer),(ROOT/ARCHIVE,permit.archive)
    )):
        raise Hold(DENIED)


def process_start_ticks():
    return int(Path("/proc/1/stat").read_text().rsplit(") ",1)[1].split()[19])


def marker_record(permit, at_ms, ticks):
    return dict(schema="C11_SUPERVISOR_FRESH_CONSUMED_V1",install=permit.install_sha,
                permit=permit.grant_sha,epoch=permit.epoch,at_ms=at_ms,process_start_ticks=ticks)


def validate_marker(permit, data, ticks, now_ms):
    marker=load(data,2048)
    instant=marker.get("at_ms")
    if (type(instant) is not int or not permit.issued_ms<=instant<permit.expires_ms
            or instant>now_ms or ticks!=marker.get("process_start_ticks")
            or canonical(marker_record(permit,instant,ticks))!=data):
        raise Hold(DENIED)


def marker_name(permit):
    return MARKER if permit.successor is None else MARKER + "-" + permit.grant_sha


def with_private_marker(prior, permit):
    """Verify original one-use marker; never retire, rename, or rewrite it."""
    from outer_seed_lock import ROOT,private_identity
    marker=ROOT/marker_name(prior)
    reference=private_identity(marker)
    fd=os.open(marker,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        before=os.fstat(f.fileno())
        data=f.read(2049)
        if not (len(data)==before.st_size<=2048 and
                (before.st_dev,before.st_ino)==reference==private_identity(marker)
                and before.st_mtime_ns==os.fstat(f.fileno()).st_mtime_ns
                and sha256(data).hexdigest()==permit.successor[1]):
            raise Hold(DENIED)
    prior_ticks=load(data,2048).get("process_start_ticks")
    if type(prior_ticks) is not int or prior_ticks<=0 or prior_ticks==process_start_ticks():
        raise Hold(DENIED)
    validate_marker(prior,data,prior_ticks,permit.issued_ms)
    return prior_ticks


def require_child_permit():
    import time as clock
    from outer_seed_lock import ROOT,private_identity
    permit=read_current(require_current=False)
    check_objects(permit)
    marker=ROOT/marker_name(permit)
    wanted=private_identity(marker)
    fd=os.open(marker,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        before=os.fstat(fd)
        raw=stream.read(2049)
        if (wanted!=(before.st_dev,before.st_ino) or len(raw)!=before.st_size or len(raw)>2048
                or wanted!=private_identity(marker) or os.fstat(fd).st_mtime_ns!=before.st_mtime_ns):
            raise Hold(DENIED)
    validate_marker(permit,raw,process_start_ticks(),clock.time_ns()//1_000_000)
