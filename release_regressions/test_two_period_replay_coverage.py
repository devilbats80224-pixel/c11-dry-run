import unittest

from two_period_replay_coverage import PERIODS, require_both


def report(name, *, reused=False, notes=''):
    start, stop = PERIODS[name]
    clocks=(stop-start)//300_000
    keys={'october':129814,'november':45860}[name]
    return dict(period=name, start_ms=start, stop_ms=stop, clocks=clocks,
                candidate_keys=keys, image='sha256:'+'a'*64,
                inputs='b'*64, outcomes='c'*64, mode='reused' if reused else 'fresh',
                notes=notes)


def check(reports, verify_receipt, expected_image='sha256:'+'a'*64):
    return require_both(reports, expected_image=expected_image,
                        expected_inputs={'october':'b'*64,'november':'b'*64},
                        expected_counts={'october':129814,'november':45860},
                        verify_receipt=verify_receipt)


class Coverage(unittest.TestCase):
    def test_one_complete_month_does_not_cover_both(self):
        with self.assertRaisesRegex(ValueError, 'PERIOD_INVENTORY'):
            check([report('november')], verify_receipt=lambda _: True)

    def test_samples_and_duplicate_or_wrong_image_fail(self):
        worse=dict(report('october'),clocks=288,candidate_keys=4527)
        with self.assertRaisesRegex(ValueError, 'PERIOD_SCOPE'):
            check([worse,report('november')], verify_receipt=lambda _: True)
        with self.assertRaisesRegex(ValueError, 'PERIOD_INVENTORY'):
            check([report('november'),report('november')], verify_receipt=lambda _: True)
        worse=dict(report('october'),image='sha256:'+'f'*64)
        with self.assertRaisesRegex(ValueError, 'DIFFERENT_IMAGES'):
            check([worse,report('november')], verify_receipt=lambda _: True)

    def test_cache_is_only_accepted_if_independently_verified(self):
        reports=[report('november'), report('october',reused=True)]
        with self.assertRaisesRegex(ValueError, 'RECEIPT_NOT_VERIFIED'):
            check(reports, verify_receipt=lambda r: r['mode']=='fresh')
        with self.assertRaisesRegex(ValueError, 'RECEIPT_NOT_VERIFIED'):
            check(reports, verify_receipt=lambda r: 'PASS')
        self.assertEqual(check(reports,verify_receipt=lambda _:True),
                         'BOTH_MODELED_REPLAY_WINDOWS_VERIFIED_NOT_WALLET')


    def test_matching_pair_still_needs_exact_selected_image_and_monthly_input(self):
        pair=[report('october'),report('november')]
        with self.assertRaisesRegex(ValueError, 'WRONG_CANDIDATE_IMAGE'):
            check(pair,verify_receipt=lambda _:True,expected_image='sha256:'+'f'*64)
        pair[1]['inputs']='f'*64
        with self.assertRaisesRegex(ValueError, 'WRONG_INPUT_PIN'):
            check(pair,verify_receipt=lambda _:True)
