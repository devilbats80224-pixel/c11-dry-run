import unittest
from hashlib import sha256
from unittest.mock import Mock

from host_release_readiness import ReadinessError
from mac_first_enrollment_apply import apply_first_review

FILES={'verify-pinned-signature':b'verifier','standing.json':b'paper only','enrollment.json':b'marker'}
REVIEW=dict(state='FIRST_INSTALL_REVIEW_ONLY',authorizes_dry_run=False,objects=[
    dict(kind=n,sha256=sha256(p).hexdigest(),mode=mode)
    for (n,p),mode in zip(FILES.items(), (0o555, 0o444, 0o444), strict=True)])


class FirstEnrollApply(unittest.TestCase):
    def test_requires_independent_approval_and_recheck_before_any_writes(self):
        for allowed,rechecks in [(False,[True,True]),(True,[True,False])]:
            writer=Mock(return_value=True)
            with self.assertRaises(ReadinessError):
                apply_first_review(REVIEW,FILES,approve=lambda _: allowed,
                    recheck=Mock(side_effect=rechecks),exclusive_transaction=writer)
            writer.assert_not_called()

    def test_drifted_bytes_fail_before_asking_owner(self):
        approval=Mock(return_value=True)
        with self.assertRaises(ReadinessError):
            apply_first_review(REVIEW,FILES|{'standing.json':b'changed'},approve=approval,
                               recheck=lambda _:True,exclusive_transaction=Mock())
        approval.assert_not_called()

    def test_final_marker_last_and_never_grants_launch(self):
        writer=Mock(return_value=True)
        outcome=apply_first_review(REVIEW,FILES,approve=lambda _:True,recheck=lambda _:True,
                                   exclusive_transaction=writer)
        self.assertEqual(outcome,'C11_MAC_PUBLIC_ENROLLMENT_COMMITTED_NOT_AUTHORIZED_TO_LAUNCH')
        self.assertEqual(writer.call_args.args[0][-1], ('enrollment.json',b'marker',0o444))


if __name__=='__main__':
    unittest.main()
