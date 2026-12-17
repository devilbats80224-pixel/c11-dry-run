"""Render the exact protected A1 service install and undo argv. Never invokes Docker."""
import argparse
import json

IMAGE = ("hashicorp/vault@sha256:"
         "5d3802fde4b13b1a7a459cc9a1d1bfab48de3ff88a8c23ed8b89ce6fd6b5ef0d")
NAME = "c11-a1-paper-transit-dedicated"
CONF = "/etc/c11-a1-paper-transit"
STATE = "/var/lib/c11-a1-paper-transit"
LABEL = "org.c11.purpose=paper_only_fresh_epoch"

# The operator owns certificate generation, seal recovery and principal enrollment.
# Configuration input contains references only; no key, token or owner-specific value.
HCL = """disable_mlock = true
ui = false
api_addr = "https://a1-c11-paper-signer.local:18272"
cluster_addr = "https://127.0.0.1:18273"
storage "raft" {
  path = "/vault/file"
  node_id = "c11-a1-paper-a1"
}
listener "tcp" {
  address = "127.0.0.1:18272"
  cluster_address = "127.0.0.1:18273"
  tls_cert_file = "/vault/config/tls/server.pem"
  tls_key_file = "/vault/config/tls/server-key.pem"
  tls_min_version = "tls12"
}
"""

def compile_plan():
    create = [
        "docker","create","--pull","never","--name",NAME,"--label",LABEL,
        "--restart","no","--network","none","--read-only","--user","100:1000",
        "--cap-drop","ALL","--security-opt","no-new-privileges","--pids-limit","64",
        "--memory","512m","--mount",f"type=bind,src={CONF},dst=/vault/config,readonly",
        "--mount",f"type=bind,src={STATE},dst=/vault/file",
        "--tmpfs","/tmp:rw,nosuid,nodev,noexec,size=16m,uid=100,gid=1000,mode=0700",
        "--entrypoint","vault",IMAGE,"server","-config=/vault/config/vault.hcl"]
    return {"state":"REVIEWED_PLAN_ONLY_NOT_AUTHORIZED","wallet_usdt":1000,
            "purpose":"paper_only_fresh_epoch","host_config_render":HCL,
            "actions":{"create_stopped":create,
                       "start_unopened_after_security_owner_gate":["docker","start",NAME],
                       "stop_only_dedicated_candidate_no_data_delete":["docker","stop",NAME]},
            "operator_evidence":[
                "Exact A1 hostname, official digest and approved config hash",
                "Dedicated state only: verify owner, permissions, exclusive empty directory, swap disabled or encrypted",
                "No loopback publication outside the dedicated network namespace; authenticated owner controls entry",
                "Separate role enrollment; preserve sealed recovery in independently approved custody",
                "On any unexpected process, label, key, mounts or state, stop before doing anything"]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan-only",action="store_true",required=True)
    p.parse_args()
    print(json.dumps(compile_plan(),sort_keys=True,indent=2))

if __name__=="__main__":
    main()
