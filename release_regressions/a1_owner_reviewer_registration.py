"""Owner reviewer registration. Accepts public proof from independently authenticated protected custody."""
import argparse
import fcntl
import hashlib,json,os,re,stat,subprocess,sys,time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature

PURPOSE="paper_only_fresh_epoch"
ACTIVE="preinit-reviewer-ed25519.pub"
AUTH="/etc/c11-a1-paper-transit/authority"

def need(x):
    if not x:raise PermissionError("C11_A1_REVIEWER_ENROLLMENT_REFUSED")

def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":")).encode("ascii")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(x):return type(x) is str and bool(re.fullmatch(r"[0-9a-f]{64}",x)) and x!="0"*64

def verify(public_bundle,challenge,authenticated_owner_digest,now):
    """authenticated_owner_digest must come from independent custodian channel, not self-signature."""
    try:
        need(type(public_bundle) is bytes and 0<len(public_bundle)<=4096
             and type(challenge) is bytes and 0<len(challenge)<=4096
             and pin(authenticated_owner_digest) and sha(public_bundle)==authenticated_owner_digest)
        o=json.loads(public_bundle)
        c=json.loads(challenge)
        need(canon(o)==public_bundle and canon(c)==challenge)
        need(set(o)=={"public_record","signature_hex"} and
             set(c)=={"schema","host_sha256","purpose","nonce","starts_ms","expires_ms"} and
             c["schema"]=="C11_A1_REVIEWER_ENROLLMENT_CHALLENGE_V1" and c["purpose"]==PURPOSE
             and pin(c["host_sha256"]) and pin(c["nonce"])
             and type(c["starts_ms"]) is int and type(c["expires_ms"]) is int
             and c["starts_ms"]<=now<c["expires_ms"]<=c["starts_ms"]+900000)
        r=o["public_record"]
        expected=dict(schema="C11_A1_REVIEWER_ENROLLMENT_PUBLIC_V1",challenge_sha256=sha(challenge),
                      host_sha256=c["host_sha256"],purpose=PURPOSE,reviewer_ed25519=r["reviewer_ed25519"])
        need(r==expected and pin(r["reviewer_ed25519"]))
        sig=bytes.fromhex(o["signature_hex"])
        need(len(sig)==64)
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(r["reviewer_ed25519"])).verify(sig,canon(r))
        return dict(pin=r["reviewer_ed25519"],nonce=c["nonce"],bundle_sha256=authenticated_owner_digest)
    except (InvalidSignature,ValueError,TypeError,KeyError,RecursionError):
        raise PermissionError("C11_A1_REVIEWER_ENROLLMENT_REFUSED") from None

def absent(d,n):
    try:os.stat(n,dir_fd=d,follow_symlinks=False)
    except FileNotFoundError:return True
    return False

def write_once(d,n,b):
    # link only after full write/fsync; never overwrite names, no partial active pin.
    t=".public-enroll-"+os.urandom(12).hex()
    fd=os.open(t,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400,dir_fd=d)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(b);f.flush();os.fsync(f.fileno())
        os.link(t,n,src_dir_fd=d,dst_dir_fd=d,follow_symlinks=False)
    finally:os.unlink(t,dir_fd=d)
    os.fsync(d)

def prepare_commit(d,validated,*,_owner=0):
    """Only protected installer calls after verify and exclusive external custody lock."""
    st=os.fstat(d)
    need(stat.S_ISDIR(st.st_mode) and st.st_uid==_owner and stat.S_IMODE(st.st_mode)==0o700)
    k,n=validated["pin"],validated["nonce"]
    need(pin(k) and pin(n) and pin(validated["bundle_sha256"]))
    used="used-reviewer-challenge-"+n
    revoked="revoked-reviewer-pin-"+k
    need(absent(d,ACTIVE) and absent(d,used) and absent(d,revoked))
    # Preserve consumed challenge even if active write fails; no silent retry.
    write_once(d,used,canon(validated))
    write_once(d,ACTIVE,(k+"\n").encode("ascii"))
    return dict(state="PIN_INSTALLED_NOT_SIMULATOR_AUTHORIZATION",fingerprint_sha256=sha(bytes.fromhex(k)))

def revoke(d,validated,*,_owner=0):
    """Only separately approved protected admin under the same exclusive custody lock."""
    st=os.fstat(d)
    need(stat.S_ISDIR(st.st_mode) and st.st_uid==_owner and stat.S_IMODE(st.st_mode)==0o700)
    k=validated["pin"];need(pin(k))
    fd=os.open(ACTIVE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==_owner and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o400
             and f.read(66)==(k+"\n").encode("ascii"))
    target="revoked-reviewer-pin-"+k
    need(absent(d,target))
    # Archive inode without overwrite, then unlink only active authority path.
    # A crash between steps leaves nlink>1, which #264 refuses.
    os.link(ACTIVE,target,src_dir_fd=d,dst_dir_fd=d,follow_symlinks=False)
    os.fsync(d)
    os.unlink(ACTIVE,dir_fd=d)
    os.fsync(d)

def root_record(d,name,*,_owner=0):
    fd=os.open(name,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=d)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==_owner and st.st_nlink==1
             and stat.S_IMODE(st.st_mode)==0o400 and 0<st.st_size<=4096)
        raw=f.read(4097)
        need(0<len(raw)<=4096)
        return raw

def register_from_custodian(d, *, now, host_sha, owner_record, _owner=0):
    """Caller must hold protected authority lock. No owner identity from request parameters."""
    need(pin(host_sha))
    a=json.loads(owner_record)
    need(canon(a)==owner_record and set(a)=={"schema","purpose","host_sha256","challenge_sha256",
                                           "owner_authenticated_public_bundle_sha256","owner_identity_digest"}
         and a["schema"]=="C11_A1_OWNER_CUSTODY_AUTHENTICATED_V1" and a["purpose"]==PURPOSE
         and a["host_sha256"]==host_sha
         and all(pin(a[k]) for k in ("challenge_sha256","owner_authenticated_public_bundle_sha256","owner_identity_digest")))
    c=root_record(d,"active-owner-enrollment-challenge.json",_owner=_owner)
    need(sha(c)==a["challenge_sha256"] and json.loads(c)["host_sha256"]==host_sha)
    b=root_record(d,"verified-owner-public-reviewer-bundle.json",_owner=_owner)
    v=verify(b,c,a["owner_authenticated_public_bundle_sha256"],now)
    return prepare_commit(d,v,_owner=_owner)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--register-only-reviewed-public-reviewer",action="store_true",required=True)
    p.parse_args()
    d=None
    try:
        need(os.geteuid()==0)
        name=subprocess.check_output(["/bin/hostname"],stderr=subprocess.DEVNULL,timeout=2).strip()
        need(bool(re.fullmatch(rb"[A-Za-z0-9.-]{1,253}",name)))
        d=os.open(AUTH,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        st=os.fstat(d)
        need(st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o700)
        # Linux advisory lock of this exact rooted authority directory. No CLI around it.
        fcntl.flock(d,fcntl.LOCK_EX|fcntl.LOCK_NB)
        a=root_record(d,"verified-owner-custody-authorization.json")
        result=register_from_custodian(d,now=time.time_ns()//1_000_000,host_sha=sha(name),owner_record=a)
    except (PermissionError,OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        print("C11_A1_REVIEWER_ENROLLMENT_REFUSED",file=sys.stderr)
        return 1
    finally:
        if d is not None:os.close(d)
    print(json.dumps(result,sort_keys=True,separators=(",",":")))
    return 0

if __name__=="__main__":
    sys.exit(main())
