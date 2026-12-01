# -*- coding: utf-8 -*-
"""Crash-consistent Phase 4 transaction journal, state machine, and atomic recovery."""

from __future__ import annotations

import phase4_exit as _core

transaction_fault = _core._transaction_fault
new_transaction_id = _core._new_transaction_id
pending_transaction = _core._pending_transaction
clear_transaction_journal = _core._clear_transaction_journal
recover_pending_transaction = _core._recover_pending_transaction
recover_single_transaction = recover_pending_transaction

__all__ = [
    "transaction_fault",
    "new_transaction_id",
    "pending_transaction",
    "clear_transaction_journal",
    "recover_pending_transaction",
    "recover_single_transaction",
]

# Fail at import time if a private name the facade exposes was renamed
# or removed from ``phase4_exit`` — a silent ``None`` alias would turn
# recovery, journaling and fsync into no-ops that report nothing.
assert hasattr(_core, '_transaction_fault') and hasattr(_core, '_new_transaction_id') and hasattr(_core, '_pending_transaction') and hasattr(_core, '_clear_transaction_journal') and hasattr(_core, '_recover_pending_transaction'), (
    "phase4 facade drifted from phase4_exit; missing: " + ", ".join(n for n in ['_transaction_fault', '_new_transaction_id', '_pending_transaction', '_clear_transaction_journal', '_recover_pending_transaction'] if not hasattr(_core, n))
)
