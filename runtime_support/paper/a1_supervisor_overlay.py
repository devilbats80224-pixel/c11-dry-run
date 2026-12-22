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
                           stage_pin_bytes, approved_stage_pin_sha256,
                           account_profile_bytes=None, approved_account_profile_sha256=None):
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
    account_configured=account_profile_bytes is not None or approved_account_profile_sha256 is not None
    if account_configured:
        if not matched(account_profile_bytes,approved_account_profile_sha256,2048):
            raise ValueError("PAPER_SUPERVISOR_OVERLAY_ACCOUNT_APPROVAL_MISMATCH")
        account=json.loads(account_profile_bytes)
        keys={"control","state","reservation","writer"}
        if (type(account) is not dict or set(account)!=keys|{"schema"}
                or account["schema"]!="C11_SHARED_ACCOUNT_RESERVATION_V1"
                or any(type(account[k]) is not list or len(account[k])!=2
                       or any(type(n) is not int or not 0<=n<2**64 for n in account[k])
                       or account[k][1]==0 for k in keys)
                or len({tuple(account[k]) for k in keys})!=4
                or account["control"][0]!=account["reservation"][0]
                or account["state"][0]!=account["writer"][0]
                or account_profile_bytes!=json.dumps(account,sort_keys=True,separators=(",",":"),
                                                       ensure_ascii=False).encode()):
            raise ValueError("PAPER_SUPERVISOR_OVERLAY_ACCOUNT_SCOPE_REFUSED")
    fields={}
    for node in ast.parse(stage_pin_bytes).body:
        if (not isinstance(node,ast.Assign) or len(node.targets)!=1
                or not isinstance(node.targets[0],ast.Name) or node.targets[0].id in fields):
            raise ValueError("PAPER_SUPERVISOR_OVERLAY_STAGE_PIN_REFUSED")
        fields[node.targets[0].id]=ast.literal_eval(node.value)
    if (fields.get("RUNTIME_SHA")!=profile["manifest"] or fields.get("CATALOG_SHA")!=profile["catalog"]
            or "AUTH_SHA" not in fields or fields["AUTH_SHA"] is not None
            or "SUPERVISOR_TRUST_SHA" in fields or "ACCOUNT_RESERVATION_SHA" in fields or fields.get("DOCKER_PAPER_HANDOFF_SHA") is not None
            or fields.get("STANDING_ENTRY_REQUIRED") not in (None,False)
            or any(name in fields for name in ("OPERATIONAL_SELECTED_ROLE","OPERATIONAL_SCOPE_SHA"))):
        raise ValueError("PAPER_SUPERVISOR_OVERLAY_STAGE_PIN_REFUSED")
    directory=os.fstat(out_fd)
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid!=os.geteuid() or (
            stat.S_IMODE(directory.st_mode)!=0o700 or os.listdir(out_fd)):
        raise PermissionError("PAPER_SUPERVISOR_OVERLAY_NOT_EMPTY_PRIVATE")
    advanced=stage_pin_bytes+f"\nSUPERVISOR_TRUST_SHA={approved_profile_sha256!r}\n".encode()
    out=[("paper_supervisor_install.json",profile_bytes),("stage_pin.py",advanced)]
    if account_configured:
        advanced+=f"ACCOUNT_RESERVATION_SHA={approved_account_profile_sha256!r}\n".encode()
        out[1]=("stage_pin.py",advanced)
        # Immutable link/readback only; host install authority separately proves
        # this bytes hash from canonical root-owned staged inode evidence.
        out.append(("account-reservation.json",account_profile_bytes))
    result={}
    for name,value in out:
        fd=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                   0o444,dir_fd=out_fd)
        with os.fdopen(fd,"wb") as file:
            file.write(value)
            file.flush()
            os.fsync(file.fileno())
        result[name]=sha256(value).hexdigest()
    os.fsync(out_fd)
    return result


def stage_owner_reviewed_overlay(*, out_fd, review_directory_fd, observed_account,
                                 verified_stage_facts, now_ms,
                                 profile_bytes, approved_profile_sha256,
                                 stage_pin_bytes, approved_stage_pin_sha256):
    """Stage matching owner custody, never activate or replace a profile.

    The protected root installer, not a CLI, supplies a fenced descriptor
    review and verified release, restore and predecessor state. The final
    derived OCI needs subsequent independent release/owner verification.
    """
    from .a1_owner_enrollment_plan import checked_owner_review
    if os.geteuid()!=0 or observed_account.get("activation_authorized") is not False:
        raise PermissionError("PAPER_SUPERVISOR_OVERLAY_OWNER_REFUSED")
    body=observed_account["profile"]
    observed_sha=sha256(body).hexdigest()
    if (observed_sha!=observed_account["sha"] or type(verified_stage_facts) is not dict
            or "account_sha" in verified_stage_facts):
        raise PermissionError("PAPER_SUPERVISOR_OVERLAY_OWNER_REFUSED")
    review=checked_owner_review(review_directory_fd,actual=verified_stage_facts|dict(account_sha=observed_sha),
                                 now_ms=now_ms)
    if review["activation_authorized"] is not False:
        raise PermissionError("PAPER_SUPERVISOR_OVERLAY_OWNER_REFUSED")
    outputs=stage_reviewed_overlay(
        out_fd=out_fd,profile_bytes=profile_bytes,approved_profile_sha256=approved_profile_sha256,
        stage_pin_bytes=stage_pin_bytes,approved_stage_pin_sha256=approved_stage_pin_sha256,
        account_profile_bytes=body,approved_account_profile_sha256=review["account_sha"])
    return dict(staged=outputs,owner_review_sha=review["review_sha"],activation_authorized=False)
