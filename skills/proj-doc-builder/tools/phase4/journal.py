# -*- coding: utf-8 -*-
"""Crash-consistent Phase 4 transaction journal, state machine, and atomic recovery."""

from __future__ import annotations

import phase4_exit as _core

transaction_fault = getattr(_core, "_transaction_fault", None)
new_transaction_id = getattr(_core, "_new_transaction_id", None)
pending_transaction = getattr(_core, "_pending_transaction", None)
clear_transaction_journal = getattr(_core, "_clear_transaction_journal", None)
recover_pending_transaction = getattr(_core, "_recover_pending_transaction", None)
recover_single_transaction = recover_pending_transaction

__all__ = [
    "transaction_fault",
    "new_transaction_id",
    "pending_transaction",
    "clear_transaction_journal",
    "recover_pending_transaction",
    "recover_single_transaction",
]
