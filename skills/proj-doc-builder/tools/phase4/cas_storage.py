# -*- coding: utf-8 -*-
"""Content-Addressable Storage (CAS), payload snapshots, receipts, and hash verification."""

from __future__ import annotations

import phase4_exit as _core

text_snapshot = _core._text_snapshot
write_exclusive_snapshot = _core._write_exclusive_snapshot
validate_manifest_snapshot = _core._validate_manifest_snapshot
require_receipt_closed_state = _core._require_receipt_closed_state

__all__ = [
    "text_snapshot",
    "write_exclusive_snapshot",
    "validate_manifest_snapshot",
    "require_receipt_closed_state",
]

# Fail at import time if a private name the facade exposes was renamed
# or removed from ``phase4_exit`` — a silent ``None`` alias would turn
# recovery, journaling and fsync into no-ops that report nothing.
assert hasattr(_core, '_text_snapshot') and hasattr(_core, '_write_exclusive_snapshot') and hasattr(_core, '_validate_manifest_snapshot') and hasattr(_core, '_require_receipt_closed_state'), (
    "phase4 facade drifted from phase4_exit; missing: " + ", ".join(n for n in ['_text_snapshot', '_write_exclusive_snapshot', '_validate_manifest_snapshot', '_require_receipt_closed_state'] if not hasattr(_core, n))
)
