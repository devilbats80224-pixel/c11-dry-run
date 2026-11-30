"""An unrelated protected paper holding must not turn off cold input repair."""
from types import SimpleNamespace as NS
from unittest.mock import patch

from freqtrade.persistence import Trade
from prepared_owner_history import BoundOwnerHistory

BULLA = NS(pair='BULLA/USDT:USDT',symbol='BULLAUSDT')
FOGO = NS(pair='FOGO/USDT:USDT')
FIGHT = NS(pair='FIGHT/USDT:USDT')
HERE = NS(pair=BULLA.pair)
journal = NS(ready=True, active={'FOGOUSDT': (0, 1), 'FIGHTUSDT': (1, 2)},
             slots=NS(pending=None))
bot = NS(_owned_revisit_no_positions=False, _owned_revisit_reconciled=True,
         _owned_revisit_protection_completed=True, entry_journal=journal,
         config={'dry_run': True}, native_paper_exchange=lambda: True)
owner = NS(worker=NS(freqtrade=bot), cold_delivery_window=lambda: True,
           tap=NS(current=lambda f:f is BULLA))


def allowed(trades):
    with patch.object(Trade,'get_open_trades',return_value=trades):
        return BoundOwnerHistory.advanced_bootstrap_allowed(owner,BULLA)


assert allowed([FOGO,FIGHT]), (
    'C11_ADVANCED_RETAINED_PEER_HOLDING_VETO expected=repair_BULLA actual=blocked_by_other_positions')
assert not allowed([FOGO,HERE]), 'C11_HELD_SYMBOL_COLD_MUTATION_BLOCK'
assert not allowed(None), 'C11_UNPROVED_NATIVE_POSITION_SCOPE_MUST_NOT_MUTATE'
journal.active[BULLA.symbol]=(2,3)
assert not allowed([FOGO,FIGHT]), 'C11_HELD_SYMBOL_JOURNAL_AUTHORITATIVE'
journal.active.pop(BULLA.symbol)
journal.slots.pending=(BULLA.symbol,1,2,None)
assert not allowed([FOGO,FIGHT]), 'C11_PENDING_SAME_SYMBOL_MUST_NOT_MUTATE'
journal.slots.pending=None
bot._owned_revisit_protection_completed=False
assert not allowed([FOGO,FIGHT]), 'C11_PEER_PROTECTION_PRIORITY_PRESERVED'
bot._owned_revisit_protection_completed=True
bot._owned_revisit_reconciled=False
assert not allowed([FOGO,FIGHT]), 'C11_RECONCILIATION_MUST_PRECEDE_DATA_OWNER_INSTALL'
print('C11_PACKAGED_ADVANCED_RETAINED_USES_TARGET_NOT_GLOBAL_FLATNESS')
