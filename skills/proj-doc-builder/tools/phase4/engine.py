# -*- coding: utf-8 -*-
"""Phase 4 engine execution: analysis, quarantine, restore, and coordinator integration."""

from __future__ import annotations

import phase4_exit as _core

analyze_project = _core.analyze_project
analyze_snapshot = _core.analyze_snapshot
report_project = _core.report_project
apply_quarantine = _core.apply_quarantine
quarantine_candidates = _core.apply_quarantine
restore_receipt = _core.restore_receipt
pending_recovery_status = _core.pending_recovery_status
recover_pending_transactions = getattr(_core, "_recover_pending_transaction", None)
main = _core.main

__all__ = [
    "analyze_project",
    "analyze_snapshot",
    "report_project",
    "apply_quarantine",
    "quarantine_candidates",
    "restore_receipt",
    "pending_recovery_status",
    "recover_pending_transactions",
    "main",
]
