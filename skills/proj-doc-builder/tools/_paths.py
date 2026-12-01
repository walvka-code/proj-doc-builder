# -*- coding: utf-8 -*-
"""Path bootstrap for the layered ``tools`` layout.

Modules live in subpackages (``core``, ``scan``, ``validate``, ``pipeline``,
``reader``) but keep flat sibling imports (`import scan_dirs`,
`import project_docs_contract as contract`, ...). Every CLI entry script and
the test ``conftest.py`` call :func:`install` so those imports resolve no matter
which directory the process was started from.
"""

from __future__ import annotations

import sys
from pathlib import Path

_TOOLS_ROOT = Path(__file__).resolve().parent
# ``phase4`` is a real package imported as ``import phase4``; only the tools root
# needs to be on the path for it.  Its modules are never imported flat, so adding
# the directory itself would inject ``engine``/``journal``/... into the top-level
# namespace for no reason.
_SUBPACKAGES = ("core", "scan", "validate", "pipeline", "reader")


def install(tools_root: str | Path | None = None) -> Path:
    """Insert the tools root and every subpackage dir at the front of ``sys.path``.

    Idempotent. Returns the effective tools root so callers can reuse it.
    """

    root = Path(tools_root).resolve() if tools_root else _TOOLS_ROOT
    for sub in _SUBPACKAGES:
        candidate = root / sub
        if candidate.is_dir():
            text = str(candidate)
            if text not in sys.path:
                sys.path.insert(0, text)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return root
