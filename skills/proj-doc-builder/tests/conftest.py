# -*- coding: utf-8 -*-
"""Test import setup for the layered, standalone proj-doc-builder tools."""

from __future__ import annotations

import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import _paths  # noqa: E402

_paths.install(TOOLS_DIR)
