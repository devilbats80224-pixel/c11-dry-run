import hashlib,json
import unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from a1_preinit_installer import bootstrap,parse_approval,IMAGE,PURPOSE,CHECK,PROBE,BASE,LABEL

HOST = "synthetic-a1-fixture"
CID = "8"*64
NOW = 1000

def fixture():
    return dict(schema="C11_A1_PREINIT_ONLY_V1",host_sha256=hashlib.sha256(HOST.encode()).hexdigest(),image=IMAGE,purpose=PURPOSE,
                ca_sha256="1"*64,leaf_sha256="2"*64,hcl_sha256="3"*64,probe_sha256="4"*64,
                precheck_sha256="5"*64,starts_ms=0,expires_ms=2000)

def docker_state():
    return {"Id":CID,"Image":IMAGE.split("@")[1],"State":{"Status":"created"},
            "HostConfig":dict(NetworkMode="none",ReadonlyRootfs=True,Privileged=False,PortBindings={},
                CapDrop=["ALL"],SecurityOpt=["no-new-privileges"],RestartPolicy={"Name":"no"},Tmpfs={"/tmp":"bounds"}),
            "Config":dict(User="100:1000",Labels={LABEL.split("=")[0]:PURPOSE},Entrypoint=["vault"],
                Cmd=["server","-config=/vault/config/vault.hcl"]),
            "Mounts":[dict(Type="bind",Source=BASE,Destination="/vault/config",RW=False),
                      dict(Type="bind",Source="/var/lib/c11-a1-paper-transit",Destination="/vault/file",RW=True)]}

def kw(approval,seen,state,health=True):
    hashes={CHECK:approval["precheck_sha256"],PROBE:approval["probe_sha256"]}
    def run(a):
        seen.append(a)
        if a==["/bin/hostname"]: return HOST+"\n"
        if a[1:2]==["create"]:return CID
        if a[:3]==["docker","inspect","--type"]:return json.dumps([state])
        if a[:3]==["docker","inspect","--format"]:return "21"
        if a[0]=="/usr/bin/nsenter":
            return json.dumps(dict(state="A1_OWNER_HANDOFF_UNINITIALIZED_NO_AUTHORIZATION" if health else "wrong",
                                   purpose=PURPOSE,wallet_usdt=1000))
        return ""
    return dict(run=run,now=lambda:NOW,hash_file=hashes.__getitem__,pause=lambda _:None)

class Preinit(unittest.TestCase):
    def test_only_independently_pinned_signature_for_exact_scope_time_and_pins(self):
        k=Ed25519PrivateKey.generate()
        other=Ed25519PrivateKey.generate()
        r=fixture()
        for changes in ({},{"purpose":"live"},{"expires_ms":NOW},{"host_sha256":"not-a-pin"},{"probe_sha256":"0"*64}):
            q=r|changes
            raw=json.dumps(q,sort_keys=True,separators=(",",":")).encode()
            with self.assertRaises(PermissionError):
                parse_approval(raw,k.sign(raw),other.public_key().public_bytes_raw().hex(),NOW)
            if not changes:
                self.assertEqual(parse_approval(raw,k.sign(raw),k.public_key().public_bytes_raw().hex(),NOW),r)
            else:
                with self.assertRaises(PermissionError):
                    parse_approval(raw,k.sign(raw),k.public_key().public_bytes_raw().hex(),NOW)

    def test_create_start_only_dedicated_and_no_initialization(self):
        o=fixture()
        seen=[]
        receipt=bootstrap(o,**kw(o,seen,docker_state()))
        self.assertEqual(receipt["container_id"],CID)
        self.assertEqual(receipt["schema"],"C11_A1_NATIVE_OWNER_HANDOFF_READY_V1")
        self.assertEqual([a for a in seen if a[:2]==["docker","start"]],[["docker","start",CID]])
        self.assertFalse(any("init" in a or "exec" in a or "rm" in a for a in seen))

    def test_fail_wrong_scope_before_start_and_stop_only_exact_cid_on_bad_health(self):
        o=fixture()
        state=docker_state()
        state["HostConfig"]["NetworkMode"]="host"
        seen=[]
        with self.assertRaises(PermissionError): bootstrap(o,**kw(o,seen,state))
        self.assertFalse(any(a[:2]==["docker","start"] for a in seen))
        seen=[]
        with self.assertRaises(PermissionError): bootstrap(o,**kw(o,seen,docker_state(),health=False))
        self.assertEqual(seen[-1],["docker","stop",CID])
