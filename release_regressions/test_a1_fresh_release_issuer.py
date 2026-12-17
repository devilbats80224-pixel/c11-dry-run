import json,unittest,base64
from a1_transit_signing_adapter import RoleAdapter,canonical
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from a1_fresh_release_issuer import bind_release_role_signer,canon,sign_reviewed_envelope

class Issuer(unittest.TestCase):
 def test_actual_caller_and_negative_envelope_preflight(self):
  from independent_release_review import digest,prepare_fresh_authorization_expectation,issue_fresh_protected_ticket
  from host_release_readiness import ReadinessError
  release,policy=Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()
  pub=release.public_key().public_bytes_raw().hex();other=policy.public_key().public_bytes_raw().hex()
  one='1'*64
  scope=dict(dry_run=True,wallet_usdt=1000,mode='FRESH_PAPER_EPOCH_V1',old_snapshot_receipt_sha=one)
  bind={k:one for k in ('candidate_runtime','catalog_digest','ci_evidence','old_backup','predecessor_digest','proof_digest')}
  bind.update(scope_digest=digest(scope),candidate_base_image='sha256:'+one,rollback_image='sha256:'+one)
  review=dict(state='FRESH_PAPER_REVIEW_NOT_AUTHORIZED',operation='paper_only_fresh_epoch',bindings=bind)
  owner=dict(schema='C11_PAPER_FRESH_EPOCH_OWNER_INTENT_V1',operation=review['operation'],state='active',review_digest=digest(review),
             scope_digest=digest(scope),policy_revision=1,owner_nonce=one,starts_ms=0,expires_ms=2000)
  e=prepare_fresh_authorization_expectation(review=review,scope=scope,policy=owner,now_ms=1000)['expected']
  authority=dict(role='independent_release',release_pin=pub,policy_pin=other,expected=e,starts_ms=0,expires_ms=2000)
  calls=[]; packets=[]
  class SyntheticProvider:
   def sign_release_ticket(self,raw,*,role,public_key_pin):
    calls.append((raw,role,public_key_pin))
    def transport(path, data):
     assert path == "/v1/transit/sign/c11-a1-paper-release"
     req=json.loads(data); assert req["key_version"] == 3 and req["prehashed"] is False
     signed=release.sign(base64.b64decode(req["input"],validate=True))
     return canonical(dict(data=dict(signature="vault:v3:"+base64.b64encode(signed).decode())))
    return RoleAdapter(role=role,key_name="c11-a1-paper-release",version=3,
                       public_pin=public_key_pin,post=transport).sign_release_ticket(raw,role=role,public_key_pin=public_key_pin)
  with self.assertRaises(PermissionError):bind_release_role_signer(load_authority=None,provider=SyntheticProvider(),clock_ms=lambda:1000)
  missing=bind_release_role_signer(load_authority=lambda:None,provider=SyntheticProvider(),clock_ms=lambda:1000)
  with self.assertRaises(PermissionError):missing(b'{}')
  staged=bind_release_role_signer(load_authority=lambda:authority,provider=SyntheticProvider(),clock_ms=lambda:1000)
  def good(packet):
   packets.append(packet)
   return staged(packet)
  def verify(raw,sig,key):
   assert key.hex()==pub
   try:release.public_key().verify(sig,raw)
   except InvalidSignature:return False
   return True
  args=dict(review=review,scope=scope,read_protected_policy=lambda:owner,read_enrolled_trust=lambda:dict(
   schema='C11_FRESH_DETACHED_TRUST_V1',release_public_key=pub,policy_public_key=other,history_quarantine=[]),
   clock_ms=lambda:1000,verify_signature=verify)
  result=issue_fresh_protected_ticket(**args,sign_release=good)
  self.assertEqual(result['state'],'FRESH_PAPER_SIGNED_NOT_STARTED')
  packet=packets[0];self.assertEqual(calls,[(bytes.fromhex(result['ticket']),'independent_release',pub)])
  self.assertNotEqual(calls[0][0],packet)
  with self.assertRaises(ReadinessError):issue_fresh_protected_ticket(**args,sign_release=release.sign)
  o=json.loads(packet)
  for p,a,t in [(packet,authority|{'role':'current_policy'},1000),
    (packet,authority|{'policy_pin':pub},1000),(packet,authority,2000),
    (packet+b' ',authority,1000),(canon(o|{'expected':e|{'policy_revision':2}}),authority,1000),
    (canon(o|{'ticket_hex':'7b7d'}),authority,1000),(canon(o|{'release_pin':other}),authority,1000)]:
   with self.assertRaises(PermissionError):sign_reviewed_envelope(p,authority=a,provider=SyntheticProvider(),clock_ms=lambda:t)
  self.assertEqual(len(calls),1)
if __name__=='__main__':unittest.main(verbosity=2)
