# -*- coding: utf-8 -*-
"""Platform-specific filesystem handles, junctions, locks, and durability synchronization."""

from __future__ import annotations

import phase4_exit as _core

fsync_directory = _core._fsync_directory
fsync_directory_windows = _core._fsync_directory_windows
identity_from_stat = _core._identity_from_stat
read_stable_regular_fd = _core._read_stable_regular_fd
rename_no_replace = _core._rename_no_replace

__all__ = [
    "fsync_directory",
    "fsync_directory_windows",
    "identity_from_stat",
    "read_stable_regular_fd",
    "rename_no_replace",
]

# Fail at import time if a private name the facade exposes was renamed
# or removed from ``phase4_exit`` — a silent ``None`` alias would turn
# recovery, journaling and fsync into no-ops that report nothing.
assert hasattr(_core, '_fsync_directory') and hasattr(_core, '_fsync_directory_windows') and hasattr(_core, '_identity_from_stat') and hasattr(_core, '_read_stable_regular_fd') and hasattr(_core, '_rename_no_replace'), (
    "phase4 facade drifted from phase4_exit; missing: " + ", ".join(n for n in ['_fsync_directory', '_fsync_directory_windows', '_identity_from_stat', '_read_stable_regular_fd', '_rename_no_replace'] if not hasattr(_core, n))
)
