# -*- coding: utf-8 -*-
"""Test import setup for the layered, standalone proj-doc-builder tools."""

import os
import sys
from pathlib import Path as _Path

# Keep byte-code caches out of the source tree. Two layers are needed:
#  * this interpreter must not compile tool modules while importing them, and
#  * every child interpreter spawned by a test (crash-injection scripts, CLI
#    subprocesses) inherits the switch through the environment.
# pytest itself may still cache this conftest.py; run `python -B -m pytest`
# when a completely cache-free tree matters.
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

TOOLS_DIR = _Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import _paths  # noqa: E402

_paths.install(TOOLS_DIR)
