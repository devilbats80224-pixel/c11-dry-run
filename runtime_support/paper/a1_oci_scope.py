"""Exact stopped OCI namespace boundary for the already approved A1 supervisor.

No Docker client or privilege is granted here. Use an independently
instrumented backend which preserves the approved descriptors. Never turn an
unreviewed container into an active runner because its labels say "paper".
"""
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

from .oi20_publication_gate import VOLUME,verify_mount_pair

IMAGE=re.compile(r"sha256:[0-9a-f]{64}",re.ASCII)
ENTRY=["python","-B","/opt/c11_owned_modules/release_stage.py"]


def _state_owners_match(held, lock, native_supervisor):
    # The launcher runs as root; its precisely scoped paper worker owns state.
    owner=(1000,2000) if native_supervisor else (os.geteuid(),os.getegid())
    return (held.st_uid,held.st_gid)==owner and (
        not native_supervisor or (lock.st_uid,lock.st_gid)==owner)


def _verify_envelope(inspect, *, installed_image, public_network, installed_environment_sha256, running):
    """The same immutable OCI process/environment checks in both phases."""
    reason="PAPER_A1_NATIVE_OCI_PROFILE_REFUSED"
    try:
        if (not IMAGE.fullmatch(installed_image) or inspect["Image"]!=installed_image
                or public_network in ("bridge","default","host","none")
                or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,62}",public_network)):
            raise ValueError(reason)
        config,host,status=inspect["Config"],inspect["HostConfig"],inspect["State"]
        env=config["Env"]
        if (type(env) is not list or any(type(item) is not str or "=" not in item for item in env)
                or len({item.split("=",1)[0] for item in env})!=len(env)
                or sha256(json.dumps(env,separators=(",",":")).encode()).hexdigest()!=installed_environment_sha256):
            raise ValueError(reason)
        keys={item.split("=",1)[0].upper() for item in env}
        if any(key.startswith(("FREQTRADE__","BINANCE","BINANCE_","CCXT_","OPENMARKET_",
                               "AWS_","PYTHONHOME","LD_PRELOAD")) for key in keys):
            raise ValueError(reason)
        if (status["Status"]!=("running" if running else "created") or status["Running"] is not running
                or inspect["Path"]!=ENTRY[0] or inspect["Args"]!=ENTRY[1:]
                or config["Entrypoint"]!=ENTRY or config.get("Cmd") not in (None,[])
                or config["User"]!="1000:2000" or config.get("Tty") is not False
                or host["NetworkMode"]!=public_network or host["ReadonlyRootfs"] is not True
                or host["Privileged"] is not False or host["CapDrop"]!=["ALL"]
                or host.get("CapAdd") or host["SecurityOpt"]!=["no-new-privileges"]
                or any(host.get(key) for key in ("Devices","DeviceRequests","DeviceCgroupRules",
                                                  "PortBindings","VolumesFrom","Links"))
                or host.get("PublishAllPorts") or host.get("PidMode") not in (None,"")
                or host.get("IpcMode") not in ("private","none")
                or host["RestartPolicy"]["Name"]!="no"):
            raise ValueError(reason)
        return installed_image
    except (OSError,TypeError,KeyError,ValueError,AttributeError) as exc:
        raise ValueError(reason) from exc


def verify_created_envelope(inspect, **scope):
    return _verify_envelope(inspect,running=False,**scope)


def verify_running_envelope(inspect, **scope):
    return _verify_envelope(inspect,running=True,**scope)


def verify_created_scope(inspect, *, installed_image, fresh_volume, public_network,
                         installed_environment_sha256, directory_fd, writer_fd,
                         authority_fd=None,authority_volume=None):
    """Reject any stopped profile that isn't the leased private state + public RO.

    Exact image and network are part of the protected one-time installation;
    callers must not pass per-account overrides. Mount source is compared to
    the actual held directory inode, not name or a mutable label alone.
    """
    reason="PAPER_A1_NATIVE_OCI_PROFILE_REFUSED"
    try:
        verify_created_envelope(inspect,installed_image=installed_image,public_network=public_network,
                                installed_environment_sha256=installed_environment_sha256)
        mounts=inspect["Mounts"]
        if authority_fd is not None:
            controls=[item for item in mounts if item["Destination"]=="/run/c11-paper-supervisor"]
            if (len(controls)!=1 or type(authority_volume) is not str
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,62}",authority_volume)
                    or authority_volume in (fresh_volume,VOLUME)):
                raise ValueError(reason)
            control=controls[0]
            host_control=Path(control["Source"])
            held_control=os.fstat(authority_fd)
            if (not host_control.is_absolute() or (control["Type"],control["Name"])!=("volume",authority_volume)
                    or control["RW"] is not False or not stat.S_ISDIR(held_control.st_mode)
                    or (held_control.st_uid,held_control.st_gid)!=(0,2000)
                    or stat.S_IMODE(held_control.st_mode)!=0o750
                    or not os.path.samestat(held_control,host_control.lstat())):
                raise ValueError(reason)
            mounts=[item for item in mounts if item is not control]
        elif authority_volume is not None:
            raise ValueError(reason)
        verify_mount_pair(mounts,fresh_epoch_volume=fresh_volume)
        source,= [Path(item["Source"]) for item in mounts if item["Name"]!=VOLUME]
        if not source.is_absolute():
            raise ValueError(reason)
        held=os.fstat(directory_fd)
        lock=os.fstat(writer_fd)
        lock_path=os.stat("c11-paper.writer.lock" if authority_fd is not None else "writer.lock",
                          dir_fd=directory_fd,follow_symlinks=False)
        if (not stat.S_ISDIR(held.st_mode) or stat.S_IMODE(held.st_mode)!=0o700
                or not _state_owners_match(held,lock,authority_fd is not None)
                or not os.path.samestat(held,source.lstat())
                or not stat.S_ISREG(lock.st_mode) or stat.S_IMODE(lock.st_mode)!=0o600
                or lock.st_nlink!=1 or not os.path.samestat(lock,lock_path)):
            raise ValueError(reason)
        fcntl.flock(writer_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return installed_image
    except (OSError,TypeError,KeyError,ValueError,AttributeError) as exc:
        raise ValueError(reason) from exc

def verify_selected_named_network(container,network,*,installed_name,expected_id,running):
    """No arbitrary private network or name-only anchor for selected mode."""
    reason="PAPER_A1_SELECTED_NAMED_NETWORK_REFUSED"
    try:
        attached=container["NetworkSettings"]["Networks"]
        want=attached[installed_name]["NetworkID"]
        if (type(running) is not bool or type(installed_name) is not str
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,62}",installed_name) is None
                or installed_name in ("bridge","default","host","none")
                or type(expected_id) is not str or re.fullmatch(r"[a-f0-9]{64}",expected_id) is None
                or container["HostConfig"]["NetworkMode"]!=installed_name or set(attached)!={installed_name}
                or network["Name"]!=installed_name or network["Id"]!=expected_id or network["Internal"] is not True
                or (want!=expected_id if running else want not in ("",expected_id))):
            raise ValueError(reason)
        return expected_id
    except (KeyError,TypeError,AttributeError) as exc:
        raise ValueError(reason) from exc


def verify_selected_mount_declaration(inspect, *, state_volume, publisher_volume):
    """The selected worker has the original exact three volumes, no extras."""
    reason="PAPER_A1_SELECTED_MOUNTS_REFUSED"
    try:
        rows=inspect["Mounts"]
        if type(rows) is not list or len(rows)!=3 or publisher_volume!=VOLUME:
            raise ValueError(reason)
        control,=[m for m in rows if m["Destination"]=="/run/c11-paper-supervisor"]
        if (control["Type"]!="volume" or control["RW"] is not False or type(control["Name"]) is not str
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,62}",control["Name"]) is None
                or control["Name"] in (state_volume,VOLUME)):
            raise ValueError(reason)
        verify_mount_pair([m for m in rows if m is not control],fresh_epoch_volume=state_volume)
    except (KeyError,TypeError,AttributeError,ValueError) as exc:
        raise ValueError(reason) from exc
