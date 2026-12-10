import unittest
from paper_host_migration import check_migration_readiness

class PaperHostMigrationTests(unittest.TestCase):
    def setup_args(self):
        return dict(
            stopped_source=True, target_writers=0, dry_run=True,
            source_book='a'*64, target_book='a'*64,
            source_publication='b'*64, candidate_publication='c'*64,
            target_publication='c'*64, target_observer_publication='c'*64,
            target_native_archive_ledger='d'*64, target_ledger_binding='d'*64,
            source_positions=((32, 'SYNTH/USDT:USDT', '5'),),
            target_positions=((32, 'SYNTH/USDT:USDT', '5'),),
            open_orders=0, unresolved=0,
        )

    def test_preflight_is_not_activation(self):
        self.assertEqual(check_migration_readiness(**self.setup_args()),
                         'PAPER_MIGRATION_MATCH_NOT_AUTHORIZED_TO_START')

    def test_current_image_refuses_new_publication(self):
        args = self.setup_args()
        args['candidate_publication'] = args['source_publication']
        with self.assertRaisesRegex(ValueError, '^C11_MIGRATION_IMAGE_PUBLICATION_MISMATCH$'):
            check_migration_readiness(**args)

    def test_new_image_cannot_reuse_old_observer_authority(self):
        args = self.setup_args()
        args['target_observer_publication'] = args['source_publication']
        with self.assertRaisesRegex(ValueError, '^C11_MIGRATION_OBSERVER_LINEAGE_MISMATCH$'):
            check_migration_readiness(**args)

    def test_copying_ledger_bytes_does_not_prove_archive_inode_lineage(self):
        args = self.setup_args()
        args['target_native_archive_ledger'] = 'e'*64
        with self.assertRaisesRegex(ValueError, '^C11_MIGRATION_NATIVE_ARCHIVE_LINEAGE_MISMATCH$'):
            check_migration_readiness(**args)

    def test_point_in_time_cash_and_holdings_must_match(self):
        for key, value in [('target_book', 'd'*64), ('target_positions', ())]:
            with self.subTest(key=key):
                args = self.setup_args()
                args[key] = value
                with self.assertRaisesRegex(ValueError, '^C11_MIGRATION_BOOK_MISMATCH$'):
                    check_migration_readiness(**args)

    def test_fail_closed_for_nonpaper_or_writer_or_unsettled(self):
        for key, value in [('dry_run', False), ('stopped_source', False),
                           ('target_writers', 1), ('open_orders', 1), ('unresolved', 1),
                           ('target_writers', False)]:
            with self.subTest(key=key):
                args = self.setup_args()
                args[key] = value
                with self.assertRaisesRegex(ValueError, '^C11_MIGRATION_UNSAFE_STATE$'):
                    check_migration_readiness(**args)

class DestinationScopeTests(unittest.TestCase):
    def test_derive_only_host_fields_and_never_hand_copy_strategy(self):
        from paper_host_migration import derive_destination_scope
        scope = dict(publication_binding='a'*64, generation_floor=22,
                     mode='C11_PAPER_ONLY', wallet_usdt=1000,
                     ledger='/c11-paper/trades.c11.paper.sqlite',
                     policy_tree_sha256='b'*64)
        mount = (1, 2, 1, 3)
        receipt = dict(status='FRESH', generation=139, left_ms=60000,
                       page_size=60, scope_binding='c'*64)
        got = derive_destination_scope(scope, mount, receipt,
                                       binding_for=lambda p: 'c'*64 if p == mount else '')
        self.assertEqual({k for k in got if got[k] != scope[k]},
                         {'publication_binding', 'generation_floor'})
        self.assertEqual(got['generation_floor'], 139)
        self.assertEqual(scope['generation_floor'], 22)

    def test_refuse_expired_or_wrong_destination_source(self):
        from paper_host_migration import derive_destination_scope
        scope = dict(publication_binding='a'*64, generation_floor=22,
                     mode='C11_PAPER_ONLY', ledger='/c11-paper/trades.c11.paper.sqlite')
        fresh = dict(status='FRESH', generation=139, left_ms=60000,
                     page_size=60, scope_binding='c'*64)
        for key, value in (('status','BROKER_CONTRACT_REFUSED'),('left_ms',0),
                           ('generation',True),('page_size',59),('scope_binding','d'*64)):
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, '^C11_MIGRATION_DESTINATION_FEED_UNVERIFIED$'):
                    derive_destination_scope(scope, (1, 2, 1, 3), {**fresh, key:value},
                                             binding_for=lambda _: 'c'*64)

if __name__ == '__main__':
    unittest.main()
