import unittest
from expired_observation import evaluate_observation, recover_confirmed_legacy_hold

class Refused(ValueError):
    pass

def reject(code, terminal=False):
    return dict(status=code, terminal=terminal, rows=[])

def projection(p, now):
    if now-p["receivedAt"] >= 60000:
        raise Refused("expired")
    if p.get("status") == 429:
        return {**reject("HTTP_429_RETRY"), "retry_delay_seconds": 113}
    if set(p)-{"startedAt","receivedAt","status","body"} or p["body"]=="bad":
        raise Refused("malformed")
    if p["body"]=="unordered":
        return reject("PROVIDER_DESCENDING_ORDER_INVALID", True)
    if p["body"]=="all invalid":
        return reject("DEGRADED_PARTIAL_OBSERVATION")
    return dict(status="FRESH_OBSERVATION" if p["body"]=="valid" else "DEGRADED_PARTIAL_OBSERVATION",terminal=False,rows=[{"symbol":"FIXTUREUSDT"}])

def old(broker, clock):
    try:
        p=broker()
        return p if "terminal" in p else projection(p, clock())
    except ValueError:
        return reject("BROKER_CONTRACT_REFUSED",True)

def frame(age, body="valid", status=200):
    return dict(startedAt=100000-age-80,receivedAt=100000-age,status=status,body=body)

class ExpiredObservation(unittest.TestCase):
    def run_frame(self,p):
        return evaluate_observation(lambda:p,lambda:100000,old,projection,reject,60)

    def test_expired_valid_never_published_and_following_fresh_is_usable(self):
        self.assertTrue(old(lambda:frame(60000),lambda:100000)["terminal"])
        for body in ("valid","partial"):
            self.assertEqual(self.run_frame(frame(60000,body)),reject("BROKER_TIMEOUT"))
        self.assertEqual(len(self.run_frame(frame(59999))["rows"]),1)
        self.assertEqual(self.run_frame(frame(60001))["rows"],[])

    def test_unchanged_hard_failures_and_provider_delay(self):
        for body in ("bad","unordered","all invalid"):
            self.assertTrue(self.run_frame(frame(60000,body))["terminal"])
        for ext in ({"startedAt":-1},{"receivedAt":100001},{"startedAt":float("inf")},{"extra":True}):
            p=frame(60001)|ext
            self.assertEqual(self.run_frame(p),old(lambda:p,lambda:100000))
        p=reject("PROVIDER_CREDENTIAL_UNAVAILABLE",True)
        self.assertEqual(self.run_frame(p),p)
        self.assertEqual(self.run_frame(frame(0,status=429))["retry_delay_seconds"],113)


    def test_operator_recovery_preserves_identity_and_refuses_other_holds(self):
        s=dict(seq=42,terminal=True,next_ms=43123,next_mono_ns=444222,clock_domain="test")
        p=dict(generation=40,observation_only=True,entry_authorized=False,orders_enabled=False,provider_ingestion=reject("BROKER_CONTRACT_REFUSED",True))
        recover=lambda s,p:recover_confirmed_legacy_hold(s,p,expected_attempt=42,expected_generation=40)
        self.assertEqual(recover(s,p),s|{"terminal":False})
        self.assertTrue(s["terminal"])
        for a,b in ((s|{"seq":43},p),(s,p|{"generation":41}),(s,p|{"orders_enabled":True}),
                    (s,p|{"provider_ingestion":reject("PROVIDER_CREDENTIAL_UNAVAILABLE",True)})):
            with self.assertRaisesRegex(ValueError,"LEGACY_HOLD_NOT_CONFIRMED"):
                recover(a,b)

if __name__=="__main__":
    unittest.main()
