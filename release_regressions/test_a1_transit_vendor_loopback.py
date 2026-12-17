"""Hosted CI only: temporary official Vault dev service with disposable separated principals."""
import base64
import hashlib
import http.client
import json
import os
import time
import unittest
from a1_transit_signing_adapter import RoleAdapter, canonical

@unittest.skipUnless(os.environ.get("C11_TRANSIT_DEV_LOOPBACK") == "1", "only run against disposable CI service")
class Vendor(unittest.TestCase):
    def request(self, method, path, body=None, token="c11-fixture-only", status=200):
        conn=http.client.HTTPConnection("127.0.0.1", 18272, timeout=3)
        try:
            conn.request(method,path,None if body is None else canonical(body),
                         {"Content-Type":"application/json","X-Vault-Token":token})
            resp=conn.getresponse()
            raw=resp.read(8193)
            self.assertEqual(resp.status,status, f"Vault fixture response status ({method})")
            self.assertLessEqual(len(raw),8192)
            return raw
        finally:
            conn.close()

    def test_real_vault_scoped_role_signatures_and_cross_denial(self):
        for _ in range(30):
            try:
                self.request("GET","/v1/sys/health")
                break
            except (OSError,http.client.HTTPException):
                time.sleep(0.5)
        else:
            self.fail("Disposable Vault failed to reach ready: expected loopback health HTTP 200")
        self.request("POST","/v1/sys/mounts/transit",dict(type="transit"),status=204)
        out={}
        for role,suffix in (("independent_release","release"),("current_policy","policy")):
            key="c11-a1-paper-"+suffix
            self.request("POST","/v1/transit/keys/"+key,
                         dict(type="ed25519",exportable=False,allow_plaintext_backup=False,derived=False),
                         status=200)
            data=json.loads(self.request("GET","/v1/transit/keys/"+key))["data"]
            self.assertFalse(data["exportable"])
            self.assertFalse(data["allow_plaintext_backup"])
            pin=base64.b64decode(data["keys"]["1"]["public_key"],validate=True).hex()
            path="/v1/transit/sign/"+key
            self.request("PUT","/v1/sys/policies/acl/"+suffix,
                         dict(policy='path "'+path[4:]+'" { capabilities = ["update"] }'), status=204)
            grant=json.loads(self.request("POST","/v1/auth/token/create",
                dict(policies=[suffix],no_default_policy=True,ttl="1m",num_uses=0)))["auth"]["client_token"]
            out[role]=(RoleAdapter(role=role,key_name=key,version=1,public_pin=pin,
                post=lambda p,b,t=grant: self.request("POST",p,json.loads(b),t)), grant)
        release,r_token=out["independent_release"]
        policy,p_token=out["current_policy"]
        self.assertNotEqual(release.public_pin,policy.public_pin)
        ticket=canonical(dict(schema="C11_PAPER_FRESH_EPOCH_RELEASE_V1",operation="paper_only_fresh_epoch",
                 issuer=hashlib.sha256(bytes.fromhex(release.public_pin)).hexdigest()))
        sign=lambda d: dict(input=base64.b64encode(d).decode(),key_version=1,prehashed=False)
        self.assertEqual(len(release.sign_release_ticket(ticket,role="independent_release",public_key_pin=release.public_pin)),64)
        wire=canonical(dict(operation="paper_only_fresh_epoch",state="disposable-ci"))
        self.assertEqual(len(policy.sign_current_wire(wire,load_exact_protected_wire=lambda:wire)),64)
        for key, token in ((release.key_name,p_token),(policy.key_name,r_token)):
            self.request("POST","/v1/transit/sign/"+key,sign(wire),token,403)
        for adapter,token in (out["independent_release"],out["current_policy"]):
            self.request("GET","/v1/transit/export/signing-key/"+adapter.key_name,None,token,403)
