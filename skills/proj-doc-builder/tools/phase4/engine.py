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
recover_pending_transactions = _core._recover_pending_transaction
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

# Fail at import time if a private name the facade exposes was renamed
# or removed from ``phase4_exit`` — a silent ``None`` alias would turn
# recovery, journaling and fsync into no-ops that report nothing.
assert hasattr(_core, '_recover_pending_transaction'), (
    "phase4 facade drifted from phase4_exit; missing: " + ", ".join(n for n in ['_recover_pending_transaction'] if not hasattr(_core, n))
)
