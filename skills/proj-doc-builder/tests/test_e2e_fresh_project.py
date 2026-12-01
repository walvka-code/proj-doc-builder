# -*- coding: utf-8 -*-
"""End-to-end happy path: the documented ``init → scaffold-dump → gen → apply``
chain must bootstrap a non-empty project on a *fresh* tree, and a zero-change
re-apply must write nothing.

This test exists because the six-phase workflow in SKILL.md was the one path
no unit test exercised end-to-end.  The review loop found that ``--init`` once
shipped without a CLAUDE.md skeleton and that ``--apply`` on an empty tree
published a ``total: 0`` manifest that then starved the scaffold of facts;
both defects survived 400+ focused unit tests because no test ran the
documented happy path from scratch.  This test runs it through the real CLI
subprocesses, exactly as a user would.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1] / "tools"
_SYNC = _TOOLS / "pipeline" / "sync_project_docs.py"
_GEN = _TOOLS / "pipeline" / "gen_docs_from_scaffold.py"
_LOAD = _TOOLS / "reader" / "load_docs.py"


def _run(script: Path, cwd: Path, *args: str, allow_failure: bool = False) -> dict:
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        # The tools print Chinese diagnostics.  A Windows runner's default
        # locale is cp1252, so the child needs a UTF-8 stdio encoding and this
        # parent must decode with one too — otherwise subprocess capture raises
        # UnicodeDecodeError and `stdout` comes back as None.
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(_TOOLS),
    }
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert allow_failure or proc.returncode == 0, (
        f"{script.name} {' '.join(args)} failed (rc={proc.returncode}):\n"
        f"stdout:\n{proc.stdout[-1200:]}\nstderr:\n{proc.stderr[-1200:]}"
    )
    return {"stdout": proc.stdout, "stderr": proc.stderr, "returncode": proc.returncode}


def _fresh_project(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    (src / "alpha.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    (src / "beta.py").write_text("def beta():\n    return 2\n", encoding="utf-8")
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "core.py").write_text("class Core:\n    pass\n", encoding="utf-8")
    return tmp_path


def test_documented_happy_path_bootstraps_a_non_empty_project(tmp_path: Path) -> None:
    root = _fresh_project(tmp_path)

    _run(_SYNC, root, ".", "--init")
    _run(_SYNC, root, ".", "--scaffold-dump", "scaffold.json", "--paths", ".", "src", "pkg")
    gen = _run(_GEN, root, "--scaffold", "scaffold.json", "--json")
    gen_payload = json.loads(gen["stdout"])
    assert gen_payload["written_count"] >= 2, (
        f"generator wrote {gen_payload['written_count']} docs; expected >=2 "
        f"(src.md + index.md). written={gen_payload['written']}"
    )

    apply = _run(_SYNC, root, ".", "--apply", "--json")
    apply_payload = json.loads(apply["stdout"])
    assert apply_payload["ok"], f"apply failed: {apply_payload}"
    manifest = json.loads((root / "project_docs" / "_manifest.json").read_text(encoding="utf-8"))
    assert manifest["total"] >= 2, (
        f"manifest total={manifest['total']}; the bootstrap must publish the "
        "generated docs, not an empty manifest"
    )

    brief = _run(_LOAD, root, ".", "--mode", "brief", "--json")
    brief_payload = json.loads(brief["stdout"])
    assert brief_payload["ok"], f"brief failed: {brief_payload}"
    assert brief_payload["counts"]["documents"] >= 2, (
        f"brief reports {brief_payload['counts']['documents']} documents; "
        "a freshly-bootstrapped project must be loadable with a non-zero tree"
    )
    assert brief_payload["manifest"]["doc_contract_version"], (
        "brief must report a real contract version derived from per-file entries"
    )


def test_zero_change_apply_writes_nothing_after_bootstrap(tmp_path: Path) -> None:
    root = _fresh_project(tmp_path)
    _run(_SYNC, root, ".", "--init")
    _run(_SYNC, root, ".", "--scaffold-dump", "scaffold.json", "--paths", ".", "src", "pkg")
    _run(_GEN, root, "--scaffold", "scaffold.json")
    _run(_SYNC, root, ".", "--apply")

    manifest_before = (root / "project_docs" / "_manifest.json").read_bytes()
    scan_before = (root / "project_docs" / "_scan_state.json").read_bytes()
    claude_before = (root / "CLAUDE.md").read_bytes()

    _run(_SYNC, root, ".", "--apply", "--json")

    assert (root / "project_docs" / "_manifest.json").read_bytes() == manifest_before, (
        "a zero-change apply must not rewrite the manifest"
    )
    assert (root / "project_docs" / "_scan_state.json").read_bytes() == scan_before, (
        "a zero-change apply must not rewrite the scan state"
    )
    assert (root / "CLAUDE.md").read_bytes() == claude_before, (
        "a zero-change apply must not rewrite CLAUDE.md"
    )


def test_full_dry_run_blocks_a_critical_failure_on_an_unchanged_doc(tmp_path: Path) -> None:
    """``--full`` is the documented pre-publish terminal gate; it must block
    when an already-published (unchanged) document has a critical check
    failure, not silently pass it advisory-only."""
    root = _fresh_project(tmp_path)
    _run(_SYNC, root, ".", "--init")
    _run(_SYNC, root, ".", "--scaffold-dump", "scaffold.json", "--paths", ".", "src", "pkg")
    _run(_GEN, root, "--scaffold", "scaffold.json")
    _run(_SYNC, root, ".", "--apply")

    src_doc = root / "project_docs" / "src.md"
    text = src_doc.read_text(encoding="utf-8")
    src_doc.write_text(
        "\n".join(line for line in text.split("\n") if not line.startswith("**导航**")),
        encoding="utf-8",
    )

    full = _run(_SYNC, root, ".", "--full", "--dry-run", "--json", allow_failure=True)
    assert full["returncode"] != 0, (
        "--full must exit non-zero when an unchanged doc fails a critical check"
    )
    payload = json.loads(full["stdout"])
    validation = payload.get("validation") or {}
    assert not payload["ok"], (
        "--full must block when an unchanged doc fails a critical check"
    )
    blocking = validation.get("blocking_failure_count", 0)
    assert blocking >= 1, (
        f"--full reported blocking_failure_count={blocking}; expected >=1"
    )
