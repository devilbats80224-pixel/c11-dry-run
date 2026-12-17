import os,tempfile,unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from a1_owner_reviewer_registration import canon,sha,verify,prepare_commit,revoke,ACTIVE,PURPOSE
def sign_pop(pin,ch):
    return canon(dict(schema="C11_A1_REVIEWER_ENROLLMENT_PUBLIC_V1",challenge_sha256=sha(canon(ch)),
                      host_sha256=ch["host_sha256"],purpose=PURPOSE,reviewer_ed25519=pin))

class Intake(unittest.TestCase):
    def test_owner_proof_freshness_independent_channel_duplicate_and_revoke(self):
        k=Ed25519PrivateKey.generate()  # ephemeral unit-test only
        c=dict(schema="C11_A1_REVIEWER_ENROLLMENT_CHALLENGE_V1",host_sha256="a"*64,purpose=PURPOSE,
               nonce="4"*64,starts_ms=10,expires_ms=20)
        raw=canon(c)
        pub=k.public_key().public_bytes_raw().hex()
        p=sign_pop(pub,c)
        bundle=b'{"public_record":'+p+b',"signature_hex":'+canon(k.sign(p).hex())+b'}'
        verified=verify(bundle,raw,sha(bundle),15)
        for wrong_digest,now in (("9"*64,15),(sha(bundle),20)):
            with self.assertRaises(PermissionError):verify(bundle,raw,wrong_digest,now)
        with tempfile.TemporaryDirectory() as t:
            os.chmod(t,0o700)
            fd=os.open(t,os.O_RDONLY|os.O_DIRECTORY)
            try:
                self.assertEqual(prepare_commit(fd,verified,_owner=os.geteuid())["state"],"PIN_INSTALLED_NOT_SIMULATOR_AUTHORIZATION")
                with self.assertRaises(PermissionError):prepare_commit(fd,verified,_owner=os.geteuid())
                revoke(fd,verified,_owner=os.geteuid())
                self.assertFalse(os.path.lexists(os.path.join(t,ACTIVE)))
                with self.assertRaises(PermissionError):
                    prepare_commit(fd,verified|dict(nonce="8"*64),_owner=os.geteuid())
            finally:os.close(fd)

    def test_protected_intake_proves_custodian_owner_and_no_unreviewed_write(self):
        from a1_owner_reviewer_registration import register_from_custodian,write_once
        k=Ed25519PrivateKey.generate()
        other=Ed25519PrivateKey.generate()
        c=dict(schema="C11_A1_REVIEWER_ENROLLMENT_CHALLENGE_V1",host_sha256="a"*64,purpose=PURPOSE,
               nonce="4"*64,starts_ms=10,expires_ms=20)
        pin=k.public_key().public_bytes_raw().hex()
        raw=canon(c)
        pop=sign_pop(pin,c)
        bundle=canon(dict(public_record=__import__("json").loads(pop),signature_hex=k.sign(pop).hex()))
        forged=canon(dict(public_record=__import__("json").loads(pop),signature_hex=other.sign(pop).hex()))
        with self.assertRaises(PermissionError): verify(forged,raw,sha(forged),15)
        auth=dict(schema="C11_A1_OWNER_CUSTODY_AUTHENTICATED_V1",purpose=PURPOSE,host_sha256=c["host_sha256"],
                  challenge_sha256=sha(raw),owner_authenticated_public_bundle_sha256=sha(bundle),owner_identity_digest="8"*64)
        with tempfile.TemporaryDirectory() as t:
            os.chmod(t,0o700)
            fd=os.open(t,os.O_RDONLY|os.O_DIRECTORY)
            try:
                write_once(fd,"active-owner-enrollment-challenge.json",raw)
                write_once(fd,"verified-owner-public-reviewer-bundle.json",bundle)
                for manifest,host,now in (
                    (auth,"9"*64,15),
                    (auth,c["host_sha256"],20),
                    (auth|dict(owner_authenticated_public_bundle_sha256=sha(forged)),c["host_sha256"],15),
                    (auth|dict(owner_identity_digest="malformed"),c["host_sha256"],15)):
                    with self.assertRaises(PermissionError):
                        register_from_custodian(fd,now=now,host_sha=host,owner_record=canon(manifest),_owner=os.geteuid())
                    self.assertFalse(os.path.lexists(os.path.join(t,ACTIVE)))
                got=register_from_custodian(fd,now=15,host_sha=c["host_sha256"],owner_record=canon(auth),_owner=os.geteuid())
                self.assertEqual(got["state"],"PIN_INSTALLED_NOT_SIMULATOR_AUTHORIZATION")
                with self.assertRaises(PermissionError):
                    register_from_custodian(fd,now=15,host_sha=c["host_sha256"],owner_record=canon(auth),_owner=os.geteuid())
            finally:os.close(fd)
