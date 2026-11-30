# -*- coding: utf-8 -*-
"""Tests for v4.3 upgrades: content-only fingerprints, drift diagnostics,
incremental validation scope, and scaffold file facts."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import scan_dirs
import sync_project_docs


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _make_valid_claude_md() -> str:
    sections = [
        ("doc-tree-instruction", "## 文档树索引\n\n- [index.md](project_docs/index.md)\n"),
        ("project-overview", "## 项目概览\n\n测试项目。\n"),
        ("common-commands", "## 常用命令\n\n```bash\npytest\n```\n"),
        ("architecture", "## 架构说明\n\n核心模块。\n"),
        ("test-structure", "## 测试结构\n\n单元测试。\n"),
        ("dependencies", "## 依赖关系\n\n无额外依赖。\n"),
    ]
    parts = ["# CLAUDE.md\n"]
    for name, body in sections:
        parts.append(
            f"<!-- AUTO-GENERATED v3.0: {name} START -->\n"
            f"{body}"
            f"<!-- AUTO-GENERATED v3.0: {name} END -->\n"
        )
    return "\n".join(parts)


def _make_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    _write(root / "CLAUDE.md", _make_valid_claude_md())
    _write(root / "src" / "alpha.py", "def compute(x):\n    return x + 1\n")
    _write(root / "src" / "beta.md", "# Beta\n\nAlpha 文档。\n")
    _write(root / "src" / "gamma" / "cfg.yaml", "name: gamma\nmode: fast\n")
    (root / "project_docs").mkdir()
    return root


def _generate_and_apply(root: Path) -> None:
    scaffold_file = root / "scaffold.json"
    sync_project_docs.synchronize_project(
        root, apply=False, force_full=True, scaffold_dump=scaffold_file
    )
    import gen_docs_from_scaffold as doc_gen

    doc_gen.generate_from_scaffold_file(
        scaffold_file,
        root,
        overwrite=True,
        timestamp="2026-11-29T00:00:00Z",
    )
    scaffold_file.unlink(missing_ok=True)
    report, code = sync_project_docs.synchronize_project(
        root, apply=True, force_full=True
    )
    assert code == sync_project_docs.EXIT_OK, report


# ---------------------------------------------------------------------------
# G7: fingerprints ignore mtime
# ---------------------------------------------------------------------------
def test_content_fingerprint_ignores_mtime_only_change(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    _generate_and_apply(root)

    target = root / "src" / "beta.md"
    stat = target.stat()
    os.utime(target, (stat.st_atime + 1000, stat.st_mtime + 1000))

    report, _ = sync_project_docs.synchronize_project(root, apply=False)
    changes = report["scan"]["changes"]
    assert "src" not in changes["modified"]
    assert "src" in changes["unchanged"]


def test_content_change_still_marks_directory_modified(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    _generate_and_apply(root)

    _write(root / "src" / "beta.md", "# Beta\n\nAlpha 文档（修订）。\n")
    report, _ = sync_project_docs.synchronize_project(root, apply=False)
    assert "src" in report["scan"]["changes"]["modified"]


# ---------------------------------------------------------------------------
# G8: change attribution names the files that moved
# ---------------------------------------------------------------------------
def test_change_attribution_names_modified_files(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    _generate_and_apply(root)

    _write(root / "src" / "beta.md", "# Beta\n\nChanged body.\n")
    _write(root / "src" / "delta.py", "VALUE = 1\n")
    report, _ = sync_project_docs.synchronize_project(root, apply=False)

    entry = report["scan"]["change_attribution"]["src"]
    assert "delta.py" in entry["added"]
    assert "beta.md" in entry["modified"]


# ---------------------------------------------------------------------------
# G9: unstable scans report which directories drifted
# ---------------------------------------------------------------------------
def test_unstable_scan_message_reports_drifting_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_project(tmp_path)
    marker = root / "src" / "beta.md"
    state = {"calls": 0}
    original = scan_dirs._scan_tree_once

    def mutating_scan(path, *, executor=None, mtime_cache=None):
        state["calls"] += 1
        marker.write_text(f"# Beta\n\nround {state['calls']}\n", encoding="utf-8")
        return original(path, executor=executor, mtime_cache=mtime_cache)

    monkeypatch.setattr(scan_dirs, "_scan_tree_once", mutating_scan)
    with pytest.raises(scan_dirs.ScanError) as excinfo:
        scan_dirs.build_candidate_state(root)
    message = str(excinfo.value)
    assert "stable two-pass snapshot" in message
    assert "drifting:" in message
    assert "src" in message


# ---------------------------------------------------------------------------
# G4: incremental runs only revalidate changed directories
# ---------------------------------------------------------------------------
def test_incremental_run_scopes_validation_to_changed_directories(
    tmp_path: Path,
) -> None:
    root = _make_project(tmp_path)
    _generate_and_apply(root)

    _write(root / "src" / "beta.md", "# Beta\n\nChanged body.\n")
    report, code = sync_project_docs.synchronize_project(root, apply=False)
    assert code in (
        sync_project_docs.EXIT_OK,
        sync_project_docs.EXIT_GATE_FAILED,
    )
    validation = report["validation"]
    assert validation["scope"] == "changed-directories"
    assert validation["unchecked_count"] >= 1
    assert "src" in str(validation["strict_paths"])

    full_report, _ = sync_project_docs.synchronize_project(
        root, apply=False, force_full=True
    )
    assert full_report["validation"]["scope"] == "all-documents"
    assert full_report["validation"]["unchecked_count"] == 0


# ---------------------------------------------------------------------------
# G1: scaffold dump carries per-file facts
# ---------------------------------------------------------------------------
def test_scaffold_dump_includes_file_facts(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    dump = tmp_path / "scaffold.json"
    sync_project_docs.synchronize_project(
        root, apply=False, force_full=True, scaffold_dump=dump
    )
    payload = json.loads(dump.read_text(encoding="utf-8"))
    assert payload["facts_enabled"] is True

    by_path = {item["path"]: item for item in payload["scaffold"]}
    alpha = {f["name"]: f for f in by_path["src"]["direct_files"]}["alpha.py"]
    assert alpha["facts"]["kind"] == "python"
    assert "compute()" in alpha["facts"]["symbols"]
    assert alpha["facts"]["lines"] == 2

    gamma = {f["name"]: f for f in by_path["src/gamma"]["direct_files"]}["cfg.yaml"]
    assert gamma["facts"]["kind"] == "config"
    assert "name" in gamma["facts"]["keys"]


def test_scaffold_facts_absent_without_dump(tmp_path: Path) -> None:
    root = _make_project(tmp_path)
    report, _ = sync_project_docs.synchronize_project(
        root, apply=False, force_full=True
    )
    scaffold = report["scan"]["worklist"]["scaffold"]
    files = [f for item in scaffold for f in item["direct_files"]]
    assert files
    assert all("facts" not in entry for entry in files)
