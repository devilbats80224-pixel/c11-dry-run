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


def _stage_overlay(*, out_fd, profile_bytes, approved_profile_sha256,
                           stage_pin_bytes, approved_stage_pin_sha256,
                           account_profile_bytes=None, approved_account_profile_sha256=None, selected=None):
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
    if selected is not None:
        # Only the fixed protected selected-role reader calls this internal
        # branch, after matching its independent owner/signer review.
        if not account_configured or fields.get("STANDING_TRUST_SHA") is not None:
            raise PermissionError("PAPER_SUPERVISOR_OVERLAY_SELECTED_REFUSED")
        role, scope_raw, scope_pin, trust_raw, trust_pin=selected
        advanced+=f"OPERATIONAL_SELECTED_ROLE={role!r}\nOPERATIONAL_SCOPE_SHA={scope_pin!r}\nSTANDING_TRUST_SHA={trust_pin!r}\n".encode()
        out[1]=("stage_pin.py",advanced)
        out.extend([("operational_selected_scope.json",scope_raw),("standing_public_trust.json",trust_raw)])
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


def stage_reviewed_overlay(*, out_fd, profile_bytes, approved_profile_sha256,
                           stage_pin_bytes, approved_stage_pin_sha256,
                           account_profile_bytes=None, approved_account_profile_sha256=None):
    """Ordinary owner staging never grants a selected admission role."""
    return _stage_overlay(
        out_fd=out_fd,profile_bytes=profile_bytes,approved_profile_sha256=approved_profile_sha256,
        stage_pin_bytes=stage_pin_bytes,approved_stage_pin_sha256=approved_stage_pin_sha256,
        account_profile_bytes=account_profile_bytes,approved_account_profile_sha256=approved_account_profile_sha256)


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


def stage_selected_owner_overlay(*, out_fd, review_directory_fd, observed_account,
                                verified_stage_facts, now_ms, profile_bytes, approved_profile_sha256,
                                stage_pin_bytes, approved_stage_pin_sha256):
    """Stage only existing independently approved purpose and public trust.

    The selected grant/instance and final derived image are strictly later,
    verified by the owner publisher. No signature is issued by this path.
    """
    from .a1_owner_enrollment_plan import _read_fixed_owner_record, _canonical, checked_owner_review
    denied="PAPER_SUPERVISOR_OVERLAY_SELECTED_REFUSED"
    def require(ok):
        if not ok:
            raise PermissionError(denied)
    require(os.geteuid()==0 and observed_account.get("activation_authorized") is False
            and type(verified_stage_facts) is dict and "account_sha" not in verified_stage_facts)
    account_raw=observed_account["profile"]
    account=observed_account["sha"]
    require(sha256(account_raw).hexdigest()==account)
    review=checked_owner_review(review_directory_fd,actual=verified_stage_facts|dict(account_sha=account),
                                now_ms=now_ms)
    policy=_read_fixed_owner_record(review_directory_fd,"approved-selected-overlay.json")
    scope=_read_fixed_owner_record(review_directory_fd,"verified-operational-role.json")
    trust=_read_fixed_owner_record(review_directory_fd,"verified-standing-public-trust.json")
    capsule,trust_bytes=_canonical(scope),_canonical(trust)
    require(set(policy)=={"schema","review_sha","role","scope_envelope_sha","role_pin","trust_pin",
                          "approved_profile_sha","stage_pin_sha","epoch","account","old_image"}
            and policy["schema"]=="C11_OWNER_SELECTED_OVERLAY_APPROVAL_V1"
            and policy["review_sha"]==review["review_sha"] and policy["account"]==account
            and policy["approved_profile_sha"]==approved_profile_sha256
            and policy["stage_pin_sha"]==approved_stage_pin_sha256
            and policy["epoch"]==verified_stage_facts["epoch"]
            and policy["old_image"]==verified_stage_facts["previous_image"]
            and policy["role"] in ("candidate","rollback")
            and sha256(capsule).hexdigest()==policy["scope_envelope_sha"]
            and sha256(trust_bytes).hexdigest()==policy["trust_pin"]
            and set(scope)=={"role","signature","policy_signature"}
            and set(trust)=={"schema","release_public_key","policy_public_key","scope_digest","ledger_digest"}
            and trust["schema"]=="C11_STANDING_ENTRY_TRUST_V1"
            and trust["release_public_key"]!=trust["policy_public_key"])
    require(all(type(scope[k]) is str and re.fullmatch(r"(?:[a-f0-9]{2})+",scope[k])
                for k in scope))
    from .a1_owner_public_signature import pinned_keys, verify_role_signature
    role_raw=verify_role_signature(scope,*pinned_keys(trust,policy["trust_pin"],_canonical))
    role=json.loads(role_raw)
    installed=json.loads(profile_bytes)
    role_fields={"schema","epoch","role","install_sha","reservation_sha","runtime","catalog","scope_digest",
                 "state","ledger","journal","writer","control","old_image"}
    observed=json.loads(account_raw)
    require(type(role) is dict and set(role)==role_fields
            and _canonical(role)==role_raw and sha256(role_raw).hexdigest()==policy["role_pin"]
            and type(observed_account.get("native_objects")) is dict
            and set(observed_account["native_objects"])=={"ledger","journal"}
            and all(role[k]==observed[k] for k in ("state","writer","control"))
            and all(role[k]==observed_account["native_objects"][k] for k in ("ledger","journal"))
            and role["schema"]=="C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1"
            and role["role"]==policy["role"] and role["epoch"]==policy["epoch"]
            and "sha256:"+role["old_image"]==policy["old_image"]
            and role["install_sha"]==approved_profile_sha256 and role["reservation_sha"]==account
            and role["runtime"]==installed["manifest"] and role["catalog"]==installed["catalog"]
            and role["scope_digest"]==trust["scope_digest"])
    outputs=_stage_overlay(
        out_fd=out_fd,profile_bytes=profile_bytes,approved_profile_sha256=approved_profile_sha256,
        stage_pin_bytes=stage_pin_bytes,approved_stage_pin_sha256=approved_stage_pin_sha256,
        account_profile_bytes=account_raw,approved_account_profile_sha256=account,
        selected=(role["role"],capsule,policy["role_pin"],trust_bytes,policy["trust_pin"]))
    return dict(staged=outputs,owner_review_sha=review["review_sha"],activation_authorized=False)
