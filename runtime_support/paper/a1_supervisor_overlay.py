"""Assemble one already-reviewed native supervisor installation overlay.

Only stages release bytes. Independent installation authority must approve
the profile and exact resulting image digest. No keys, host mutation, or
per-account material is created here.
"""
import ast
from hashlib import sha256
import json
import os
import re
import stat

HEX=re.compile(r"[0-9a-f]{64}",re.ASCII)


def stage_reviewed_overlay(*, out_fd, profile_bytes, approved_profile_sha256,
                           stage_pin_bytes, approved_stage_pin_sha256):
    def matched(raw,pin,cap):
        return (type(raw) is bytes and 0<len(raw)<=cap and type(pin) is str
                and HEX.fullmatch(pin) and sha256(raw).hexdigest()==pin)
    if (not matched(profile_bytes,approved_profile_sha256,4096)
            or not matched(stage_pin_bytes,approved_stage_pin_sha256,16384)):
        raise ValueError("PAPER_SUPERVISOR_OVERLAY_APPROVAL_MISMATCH")
    profile=json.loads(profile_bytes)
    if (
        type(profile) is not dict
        or set(profile)!={"schema","installation_id","manifest","catalog","public_mount","paper_only"}
        or profile["schema"]!="C11_SUPERVISOR_INSTALL_V1" or profile["paper_only"] is not True
        or any(type(profile[k]) is not str or not HEX.fullmatch(profile[k])
               for k in ("installation_id","manifest","catalog"))
        or type(profile["public_mount"]) is not list or len(profile["public_mount"])!=4
        or any(type(n) is not int or not 0<n<2**64 for n in profile["public_mount"])
        or profile_bytes!=json.dumps(profile,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    ):
        raise ValueError("PAPER_SUPERVISOR_OVERLAY_PROFILE_REFUSED")
    fields={}
    for node in ast.parse(stage_pin_bytes).body:
        if (not isinstance(node,ast.Assign) or len(node.targets)!=1
                or not isinstance(node.targets[0],ast.Name) or node.targets[0].id in fields):
            raise ValueError("PAPER_SUPERVISOR_OVERLAY_STAGE_PIN_REFUSED")
        fields[node.targets[0].id]=ast.literal_eval(node.value)
    if (fields.get("RUNTIME_SHA")!=profile["manifest"] or fields.get("CATALOG_SHA")!=profile["catalog"]
            or "AUTH_SHA" not in fields or fields["AUTH_SHA"] is not None
            or "SUPERVISOR_TRUST_SHA" in fields or fields.get("DOCKER_PAPER_HANDOFF_SHA") is not None
            or fields.get("STANDING_ENTRY_REQUIRED") not in (None,False)):
        raise ValueError("PAPER_SUPERVISOR_OVERLAY_STAGE_PIN_REFUSED")
    directory=os.fstat(out_fd)
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=os.geteuid() or (
            stat.S_IMODE(directory.st_mode)!=0o700 or os.listdir(out_fd)):
        raise PermissionError("PAPER_SUPERVISOR_OVERLAY_NOT_EMPTY_PRIVATE")
    advanced=stage_pin_bytes+f"\nSUPERVISOR_TRUST_SHA={approved_profile_sha256!r}\n".encode()
    result={}
    for name,value in (("paper_supervisor_install.json",profile_bytes),("stage_pin.py",advanced)):
        fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                   0o444,dir_fd=out_fd)
        with os.fdopen(fd,"wb") as file:
            file.write(value)
            file.flush()
            os.fsync(file.fileno())
        result[name]=sha256(value).hexdigest()
    os.fsync(out_fd)
    return result
