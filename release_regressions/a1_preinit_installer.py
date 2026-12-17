"""Dedicated unopened Vault bootstrap; no keys, tokens, init, account or trading features."""
import argparse
import hashlib
import json
import os
import stat
from pathlib import Path
import re
import subprocess
import sys
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from a1_transit_install_plan import compile_plan, IMAGE, NAME, LABEL
from a1_transit_owner_handoff import unique

PURPOSE = "paper_only_fresh_epoch"
BASE = "/etc/c11-a1-paper-transit"
PROBE = BASE+"/a1_transit_owner_handoff.py"
CHECK = BASE+"/a1_transit_onhost_before_create.sh"
REVIEWER = BASE+"/authority/preinit-reviewer-ed25519.pub"
DENIED = "C11_A1_PREINIT_INSTALL_REFUSED"
FIELDS = {"schema","host_sha256","image","purpose","ca_sha256","leaf_sha256","hcl_sha256","probe_sha256",
          "precheck_sha256","starts_ms","expires_ms"}

def require(ok):
    if not ok:
        raise PermissionError(DENIED)

def hex_pin(value):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{64}",value) and value!="0"*64

def file_hash(path):
    with open(path,"rb") as f:
        h=hashlib.sha256()
        for block in iter(lambda:f.read(65536),b""):
            h.update(block)
        return h.hexdigest()

def enrolled_reviewer_pin():
    # Exact independent public pin file from the separately approved host custodian.
    # The caller cannot specify a verifier or substitute nonce/approval metadata.
    require(os.geteuid()==0)
    d=os.open(BASE+"/authority",os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    try:
        mode=os.fstat(d)
        require(mode.st_uid==0 and stat.S_IMODE(mode.st_mode)==0o700)
        fd=os.open(Path(REVIEWER).name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o400)
            return f.read(66).decode("ascii").strip()
    finally:
        os.close(d)


def parse_approval(raw, sig, independent_reviewer_pin, now):
    try:
        require(type(raw) is bytes and 0 < len(raw) <= 8192 and len(sig)==64 and hex_pin(independent_reviewer_pin))
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(independent_reviewer_pin)).verify(sig,raw)
        ob=json.loads(raw,object_pairs_hook=unique)
        require(type(ob) is dict and set(ob)==FIELDS
                and raw==json.dumps(ob,sort_keys=True,separators=(",",":")).encode()
                and (ob["schema"],ob["image"],ob["purpose"])==
                ("C11_A1_PREINIT_ONLY_V1",IMAGE,PURPOSE))
        require(all(hex_pin(ob[k]) for k in ("host_sha256","ca_sha256","leaf_sha256","hcl_sha256","probe_sha256","precheck_sha256")))
        start,end=ob["starts_ms"],ob["expires_ms"]
        require(type(start) is int and type(end) is int and start<=now<end<=start+900000)
        return ob
    except (InvalidSignature,ValueError,TypeError,RecursionError):
        raise PermissionError(DENIED) from None

def attest_effective(cfg,cid):
    conf=cfg["HostConfig"]
    require(cfg["Id"]==cid and cfg["Image"]==IMAGE.split("@")[1] and cfg["State"]["Status"]=="created")
    require(conf["NetworkMode"]=="none" and conf["ReadonlyRootfs"] is True
            and not conf["Privileged"] and not conf["PortBindings"]
            and conf["CapDrop"]==["ALL"] and set(conf["SecurityOpt"])=={"no-new-privileges"}
            and conf["RestartPolicy"]["Name"]=="no")
    require(cfg["Config"]["User"]=="100:1000"
            and cfg["Config"]["Labels"].get(LABEL.split("=")[0])==PURPOSE
            and cfg["Config"]["Entrypoint"]==["vault"]
            and cfg["Config"]["Cmd"]==["server","-config=/vault/config/vault.hcl"])
    require({(m["Type"],m["Source"],m["Destination"],m["RW"]) for m in cfg["Mounts"] if m["Type"]!="tmpfs"}==
            {("bind",BASE,"/vault/config",False),("bind","/var/lib/c11-a1-paper-transit","/vault/file",True)})
    require(set((conf.get("Tmpfs") or {}))=={"/tmp"})

def bootstrap(approval, *, run, now, hash_file=file_hash, pause=time.sleep):
    """Run only after independent signature check in main; backend injected for tests only."""
    end=approval["expires_ms"]
    host=run(["/bin/hostname"]).strip()
    require(now()<end and re.fullmatch(r"[a-zA-Z0-9.-]{1,253}",host)
            and hashlib.sha256(host.encode("ascii")).hexdigest()==approval["host_sha256"])
    require(hash_file(CHECK)==approval["precheck_sha256"] and hash_file(PROBE)==approval["probe_sha256"])
    run(["/bin/bash",CHECK,approval["leaf_sha256"],approval["ca_sha256"],approval["hcl_sha256"]])
    require(now()<end)
    cfg=compile_plan()
    cid=run(cfg["actions"]["create_stopped"]).strip()
    require(hex_pin(cid))
    state=json.loads(run(["docker","inspect","--type","container",cid]))
    require(type(state) is list and len(state)==1)
    attest_effective(state[0],cid)
    require(now()<end)
    # No docker exec: probe reaches the already-open public health endpoint in the
    # container network namespace. No secrets are forwarded.
    run(["docker","start",cid])
    try:
        pid=run(["docker","inspect","--format","{{.State.Pid}}",cid]).strip()
        require(pid.isdecimal() and int(pid)>0)
        argv=["/usr/bin/nsenter","-t",pid,"-n","--","/usr/bin/python3",PROBE,
              "--owner-approved-ca",BASE+"/tls/owner-ca.pem","--independently-approved-leaf-sha256",approval["leaf_sha256"]]
        for _ in range(8):
            require(now()<end)
            try:
                health=json.loads(run(argv))
            except (OSError,ValueError,subprocess.SubprocessError):
                pause(1)
                continue
            require(health["state"]=="A1_OWNER_HANDOFF_UNINITIALIZED_NO_AUTHORIZATION"
                    and health["purpose"]==PURPOSE and health["wallet_usdt"]==1000)
            return {"schema":"C11_A1_NATIVE_OWNER_HANDOFF_READY_V1","purpose":PURPOSE,"host":host,
                    "image":IMAGE.split("@")[1],"container_id":cid,
                    **{k:approval[k] for k in ("leaf_sha256","ca_sha256","probe_sha256")}}
        raise PermissionError(DENIED)
    except BaseException:
        # Roll back only own new service by immutable CID. Never delete config/state.
        run(["docker","stop",cid])
        raise

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--approved-canonical-receipt",required=True,type=Path)
    p.add_argument("--reviewer-signature",required=True,type=Path)
    p.add_argument("--start-only-unopened-service",action="store_true",required=True)
    a=p.parse_args()
    now=lambda:time.time_ns()//1_000_000
    def run(cmd):
        r=subprocess.run(cmd,stdin=subprocess.DEVNULL,capture_output=True,timeout=25,
                         env={"PATH":"/usr/bin:/bin","LANG":"C"})
        if r.returncode:
            raise subprocess.CalledProcessError(r.returncode,cmd[:1])
        return r.stdout.decode("utf-8")
    try:
        with a.approved_canonical_receipt.open("rb") as f:
            raw=f.read(8193)
        with a.reviewer_signature.open("rb") as f:
            signature=f.read(65)
        approval=parse_approval(raw,signature,enrolled_reviewer_pin(),now())
        receipt=bootstrap(approval,run=run,now=now)
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        print(DENIED,file=sys.stderr)
        return 1
    print(json.dumps(receipt,sort_keys=True,separators=(",",":")))
    return 0

if __name__=="__main__":
    sys.exit(main())
