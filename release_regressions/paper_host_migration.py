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


def derive_destination_scope(source_scope, target_mount, receipt, *, binding_for):
    """Return a candidate scope, not authorization or startup evidence.

    Supply a fresh receipt already validated by the native Publication reader
    against its actual read-only target mount. The provenance verifier must
    bind the complete derived scope and repeat the checks at activation.
    """
    if (type(source_scope) is not dict
            or source_scope.get('mode') != 'C11_PAPER_ONLY'
            or source_scope.get('ledger') != '/c11-paper/trades.c11.paper.sqlite'
            or type(source_scope.get('generation_floor')) is not int
            or source_scope['generation_floor'] < 1
            or re.fullmatch('[a-f0-9]{64}', str(source_scope.get('publication_binding'))) is None
            or type(target_mount) is not tuple or len(target_mount) != 4
            or any(type(n) is not int or n <= 0 for n in target_mount)):
        raise ValueError('C11_MIGRATION_EVIDENCE_INVALID')
    binding = binding_for(target_mount)
    if (type(binding) is not str or re.fullmatch('[a-f0-9]{64}', binding) is None
            or type(receipt) is not dict or receipt.get('scope_binding') != binding
            or receipt.get('status') not in ('FRESH', 'FRESH_PARTIAL')
            or type(receipt.get('generation')) is not int
            or not 0 < receipt['generation'] < 2**53
            or type(receipt.get('left_ms')) is not int
            or not 0 < receipt['left_ms'] <= 60_000
            or type(receipt.get('page_size')) is not int or receipt['page_size'] != 60):
        raise ValueError('C11_MIGRATION_DESTINATION_FEED_UNVERIFIED')
    generation_floor = receipt['generation']
    if binding == source_scope['publication_binding']:
        generation_floor = max(generation_floor, source_scope['generation_floor'])
    return {**source_scope, 'publication_binding': binding, 'generation_floor': generation_floor}
