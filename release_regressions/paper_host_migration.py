"""Compare independently gathered paper handoff evidence across hosts.

This check grants no launch authority and never opens or rebinds a database.
The deployment operator must collect the book snapshot, current positions,
writer status and native publication bindings independently on both hosts.
"""
import re


def check_migration_readiness(*, stopped_source, target_writers, dry_run,
                              source_book, target_book, source_publication,
                              candidate_publication, target_publication,
                              target_observer_publication, target_native_archive_ledger,
                              target_ledger_binding, source_positions,
                              target_positions, open_orders, unresolved):
    if (stopped_source is not True or dry_run is not True
            or any(type(n) is not int or n != 0
                   for n in (target_writers, open_orders, unresolved))):
        raise ValueError('C11_MIGRATION_UNSAFE_STATE')
    if any(type(s) is not str or re.fullmatch('[a-f0-9]{64}', s) is None
           for s in (source_book, target_book, source_publication,
                     candidate_publication, target_publication,
                     target_observer_publication, target_native_archive_ledger,
                     target_ledger_binding)):
        raise ValueError('C11_MIGRATION_EVIDENCE_INVALID')
    if (source_book != target_book or type(source_positions) is not tuple
            or type(target_positions) is not tuple or source_positions != target_positions):
        raise ValueError('C11_MIGRATION_BOOK_MISMATCH')
    if candidate_publication != target_publication:
        raise ValueError('C11_MIGRATION_IMAGE_PUBLICATION_MISMATCH')
    if target_observer_publication != target_publication:
        raise ValueError('C11_MIGRATION_OBSERVER_LINEAGE_MISMATCH')
    if target_native_archive_ledger != target_ledger_binding:
        raise ValueError('C11_MIGRATION_NATIVE_ARCHIVE_LINEAGE_MISMATCH')
    return 'PAPER_MIGRATION_MATCH_NOT_AUTHORIZED_TO_START'
