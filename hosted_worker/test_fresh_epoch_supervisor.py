"""Unsigned scoped permit verification; this does not provision a live host."""
import hashlib
import unittest

from binding import Hold,canonical


class SupervisorPermitTest(unittest.TestCase):
    def test_single_install_accepts_two_unique_empty_epoch_authorities_without_signer(self):
        from supervisor_epoch import marker_record,validate_marker,verify_permit
        from stage_pin import CATALOG_SHA,RUNTIME_SHA
        profile=dict(schema="C11_SUPERVISOR_INSTALL_V1",installation_id="a"*64,
                     manifest=RUNTIME_SHA,catalog=CATALOG_SHA,public_mount=[1,2,3,4],paper_only=True)
        local=canonical(profile)
        pin=hashlib.sha256(local).hexdigest()
        a=dict(schema="C11_SUPERVISOR_PURE_EPOCH_V1",install_sha=pin,epoch="e"*64,
               issued_ms=1000,expires_ms=61000,state_volume=[5,6],ledger=[5,7],archive=[5,8],writer=[5,9],
               generation_floor=10,mode="FRESH_PAPER_EPOCH_V1",dry_run=True,wallet_usdt=1000)
        b=a | dict(epoch="f"*64,state_volume=[10,11],ledger=[10,12],archive=[10,13],writer=[10,14])
        def checked(grant,*,image=RUNTIME_SHA,own=pin,now=2000):
            return verify_permit(profile,local,own,grant,canonical(grant),
                                 manifest=image,catalog=CATALOG_SHA,now=now)
        first,second=checked(a),checked(b)
        self.assertNotEqual(first.volume,second.volume)
        self.assertNotEqual(first.grant_sha,second.grant_sha)
        self.assertEqual(first.scope()["wallet_usdt"],1000)
        self.assertEqual(first.install_sha,second.install_sha)
        for grant in (a | {"dry_run":False},a | {"wallet_usdt":500},
                      a | {"ledger":a["writer"]},a | {"ledger":[2,7]},a | {"signature":"not used"}):
            with self.assertRaises(Hold):
                checked(grant)
        for invalid in ({"own":"d"*64},{"image":"c"*64},{"now":61000}):
            with self.assertRaises(Hold):
                checked(a,**invalid)
        receipt=canonical(marker_record(first,2500,400))
        validate_marker(first,receipt,400,4100)
        for permit,ticks in ((second,400),(first,401)):
            with self.assertRaises(Hold):
                validate_marker(permit,receipt,ticks,4100)

    def test_distinct_successor_receipt_never_reuses_predecessor_marker(self):
        from supervisor_epoch import MARKER,marker_name,marker_record,validate_marker,verify_permit
        from stage_pin import CATALOG_SHA,RUNTIME_SHA
        profile=dict(schema="C11_SUPERVISOR_INSTALL_V1",installation_id="a"*64,
                     manifest=RUNTIME_SHA,catalog=CATALOG_SHA,public_mount=[1,2,3,4],paper_only=True)
        raw=canonical(profile); pin=hashlib.sha256(raw).hexdigest()
        old=dict(schema="C11_SUPERVISOR_PURE_EPOCH_V1",install_sha=pin,epoch="e"*64,
                 issued_ms=1000,expires_ms=2000,state_volume=[5,6],ledger=[5,7],archive=[5,8],writer=[5,9],
                 generation_floor=10,mode="FRESH_PAPER_EPOCH_V1",dry_run=True,wallet_usdt=1000)
        def verify(grant,now):
            return verify_permit(profile,raw,pin,grant,canonical(grant),manifest=RUNTIME_SHA,catalog=CATALOG_SHA,now=now)
        first=verify(old,1500)
        predecessor=canonical(marker_record(first,1400,100))
        new=old|dict(epoch="f"*64,issued_ms=2001,expires_ms=3001,successor={
            "grant":first.grant_sha,"marker":hashlib.sha256(predecessor).hexdigest(),"container":"b"*64,"status":"c"*64})
        fresh=verify(new,2500)
        self.assertEqual(first.ledger,fresh.ledger)
        self.assertEqual(marker_name(first),MARKER)
        self.assertEqual(marker_name(fresh),MARKER+"-"+fresh.grant_sha)
        validate_marker(fresh,canonical(marker_record(fresh,2400,101)),101,2500)
        with self.assertRaises(Hold):
            validate_marker(fresh,predecessor,100,2500)
        bounded=new|{"successor":new["successor"]|{"constructor":True}}
        continuation=verify(bounded,2500)
        self.assertTrue(continuation.constructor_continuation)
        self.assertFalse(fresh.constructor_continuation)
        self.assertNotEqual(marker_name(continuation),marker_name(fresh))
        for invalid in (1,False,"true",None):
            with self.assertRaises(Hold):
                verify(new|{"successor":new["successor"]|{"constructor":invalid}},2500)
        for evidence in (None, {}, new["successor"]|{"status":new["successor"]["grant"]}):
            with self.assertRaises(Hold):
                verify(new|{"successor":evidence},2500)

    def test_default_candidate_declines_without_installed_authority_and_rejects_legacy_conflict(self):
        from unittest.mock import patch
        from release_stage import dispatch_entry
        from supervisor_epoch import read_current
        with self.assertRaises(Hold):
            read_current()
        with patch("release_stage.activate_supervisor_paper",return_value=7) as route:
            self.assertEqual(dispatch_entry([],object(),object(),standing_required=False,
                                             supervisor_paper=True),7)
            self.assertEqual(dispatch_entry([],object(),object(),standing_required=False,
                        supervisor_paper=True,detached_paper=True),2)
            route.assert_called_once()
