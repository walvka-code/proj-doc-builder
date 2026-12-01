# -*- coding: utf-8 -*-
"""Phase 4 modular subpackage providing structured access to Phase 4 subsystems.

Submodules:
- ``platform_handles``: Platform-specific Win32/POSIX handles, locks, reparse points, and fsync.
- ``cas_storage``: Content-Addressable Storage, SHA-256 fingerprinting, receipts, and payloads.
- ``journal``: Crash-consistent transaction journal, state machine, and recovery.
- ``engine``: Candidate analysis, quarantine execution, receipt restoration, and coordinator integration.
"""

from __future__ import annotations

import phase4_exit as _core

EXIT_OK = _core.EXIT_OK
EXIT_REFUSED = _core.EXIT_REFUSED
EXIT_OPERATIONAL_FAILURE = _core.EXIT_OPERATIONAL_FAILURE

AUTO_MARKER = _core.AUTO_MARKER
QUARANTINE_DIRNAME = _core.QUARANTINE_DIRNAME
RECEIPT_FILENAME = _core.RECEIPT_FILENAME
PAYLOAD_DIRNAME = _core.PAYLOAD_DIRNAME
QUARANTINE_REASON = _core.QUARANTINE_REASON

Phase4Refusal = _core.Phase4Refusal
Phase4OperationalError = _core.Phase4OperationalError
Phase4Error = _core.Phase4Refusal
ReceiptRecord = _core.ReceiptRecord
Analysis = _core.Analysis
ProjectAnalysis = _core.Analysis
SourceInventory = _core.SourceInventory

analyze_project = _core.analyze_project
analyze_snapshot = _core.analyze_snapshot
report_project = _core.report_project
apply_quarantine = _core.apply_quarantine
quarantine_candidates = _core.apply_quarantine
restore_receipt = _core.restore_receipt
pending_recovery_status = _core.pending_recovery_status
# ``_recover_pending_transaction`` is a private implementation name; expose it
# as an explicit alias so a rename in ``phase4_exit`` fails loudly at import
# instead of silently binding the alias to ``None`` (which would make
# ``--recover`` a no-op that reports nothing).
recover_pending_transactions = _core._recover_pending_transaction
main = _core.main

# Drift guard: every private name the facade re-exports must still exist on
# ``phase4_exit``.  ``getattr(..., None)`` aliases in the submodules silently
# become ``None`` on rename, so we assert here once at package import.
assert hasattr(_core, "_recover_pending_transaction"), (
    "phase4 facade drifted from phase4_exit; missing: "
    + ", ".join(
        n for n in ("_recover_pending_transaction",) if not hasattr(_core, n)
    )
)

__all__ = [
    "EXIT_OK",
    "EXIT_REFUSED",
    "EXIT_OPERATIONAL_FAILURE",
    "AUTO_MARKER",
    "QUARANTINE_DIRNAME",
    "RECEIPT_FILENAME",
    "PAYLOAD_DIRNAME",
    "QUARANTINE_REASON",
    "Phase4Refusal",
    "Phase4OperationalError",
    "Phase4Error",
    "ReceiptRecord",
    "Analysis",
    "ProjectAnalysis",
    "SourceInventory",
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
