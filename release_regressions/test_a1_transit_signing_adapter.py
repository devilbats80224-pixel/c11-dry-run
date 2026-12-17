import base64, hashlib, json, unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from a1_transit_signing_adapter import RoleAdapter,canonical

class Adapter(unittest.TestCase):
    def setUp(self):
        self.release,self.policy=Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()
        self.rpin,self.ppin=(k.public_key().public_bytes_raw().hex() for k in (self.release,self.policy))
        self.events=[]
        self.ticket=canonical(dict(schema="C11_PAPER_FRESH_EPOCH_RELEASE_V1",operation="paper_only_fresh_epoch",
                                   issuer=hashlib.sha256(bytes.fromhex(self.rpin)).hexdigest()))
        self.wire=canonical(dict(state="synthetic-policy",operation="paper_only_fresh_epoch"))

    def backend(self,k, *, version=3,bad=None):
        def post(path,raw):
            self.events.append(path)
            call=json.loads(raw)
            self.assertEqual(set(call),{"key_version","prehashed","input"})
            self.assertEqual(call["key_version"],3)
            self.assertIs(call["prehashed"],False)
            val=k.sign(base64.b64decode(call["input"],validate=True))
            return bad or canonical(dict(data=dict(signature=f"vault:v{version}:"+base64.b64encode(val).decode())))
        return post

    def a(self,role,post):
        r=role=="independent_release"
        return RoleAdapter(role=role,key_name="c11-a1-paper-"+("release" if r else "policy"),
                           version=3,public_pin=self.rpin if r else self.ppin,post=post)

    def rs(self,post, body=None):
        return self.a("independent_release",post).sign_release_ticket(
            self.ticket if body is None else body,role="independent_release",public_key_pin=self.rpin)

    def test_distinct_roles_and_exact_bytes(self):
        self.release.public_key().verify(self.rs(self.backend(self.release)),self.ticket)
        b=self.a("current_policy",self.backend(self.policy))
        self.policy.public_key().verify(b.sign_current_wire(self.wire,load_exact_protected_wire=lambda:self.wire),self.wire)
        self.assertEqual(self.events,["/v1/transit/sign/c11-a1-paper-release","/v1/transit/sign/c11-a1-paper-policy"])

    def test_wrong_scope_or_wrong_wire_before_backend(self):
        with self.assertRaises(PermissionError):
            self.rs(self.backend(self.release),self.ticket.replace(b"paper_only_fresh_epoch",b"unsafe"))
        b=self.a("current_policy",self.backend(self.policy))
        with self.assertRaises(PermissionError):
            b.sign_current_wire(self.wire+b" ",load_exact_protected_wire=lambda:self.wire)
        self.assertEqual(self.events,[])

    def test_wrong_signed_version_fails(self):
        with self.assertRaises(PermissionError):
            self.rs(self.backend(self.release,version=4))

    def test_valid_signature_under_other_role_fails(self):
        with self.assertRaises(PermissionError):
            self.rs(self.backend(self.policy))

    def test_duplicate_fields_and_corrupt_encoding_fail(self):
        for bad in (b'{"data":{"signature":"vault:v3:ABC!"}}',
                    b'{"data":{"signature":"a","signature":"b"}}'):
            with self.subTest(bad=bad),self.assertRaises(PermissionError):
                self.rs(self.backend(self.release,bad=bad))

    def test_wrong_fixed_key_name_fails_before_transport(self):
        with self.assertRaises(ValueError):
            RoleAdapter(role="independent_release",key_name="c11-a1-paper-policy",
                        version=3,public_pin=self.rpin,post=self.backend(self.policy))
