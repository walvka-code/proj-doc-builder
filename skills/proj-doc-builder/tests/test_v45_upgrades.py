# -*- coding: utf-8 -*-
"""v4.5.2 upgrades: ``--full`` really is the final gate, honest ``first_run``,
and an actionable message for a relocated project.

Three defects this locks down (found by the review loop after 4.5.1):

* ``--full`` cleared ``comparison_previous``, so ``strict_paths`` was empty and the
  advertised "发布前的终审档位" blocked nothing while validating every document
  purely advisorily. Now, when a committed v2 baseline exists, critical check
  failures on *any* document block under ``--full``; advisory richness checks stay
  advisory so an in-progress migration is not deadlocked.
* ``first_run`` was derived from the candidate's own ``baseline.schema_version``,
  which ``--full`` deliberately clears — so every ``--full`` run of an established
  project printed "本轮为首轮同步（baseline.schema_version != 2）" and told the user
  to "use --full" while already using it.
* a committed ``_scan_state.json`` is bound to the absolute project path, so a clone
  or rename failed with a bare "belongs to a different project root" and no remedy.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

import scan_dirs
import sync_project_docs

SYNCED = "2026-11-28T00:00:00Z"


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


def _setup_mini_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    _write(root / "CLAUDE.md", _make_valid_claude_md())
    _write(root / "src" / "alpha.py", '"""Alpha module."""\n\ndef compute(x):\n    return x + 1\n')
    _write(root / "src" / "beta.py", '"""Beta module."""\n\nclass Runner:\n    pass\n')
    (root / "project_docs").mkdir()
    return root


def _generate_and_apply(root: Path) -> None:
    scaffold_file = root / "scaffold.json"
    _, code = sync_project_docs.synchronize_project(
        root, apply=False, force_full=True, scaffold_dump=scaffold_file
    )
    assert code in (sync_project_docs.EXIT_OK, sync_project_docs.EXIT_GATE_FAILED)
    import gen_docs_from_scaffold as doc_gen

    doc_gen.generate_from_scaffold_file(
        scaffold_file, root, overwrite=True, timestamp=SYNCED
    )
    scaffold_file.unlink(missing_ok=True)
    report, code = sync_project_docs.synchronize_project(root, apply=True)
    assert code == sync_project_docs.EXIT_OK, report.get("errors")


def _drop_section(doc: Path, heading: str) -> None:
    text = doc.read_text(encoding="utf-8")
    pruned = re.sub(
        rf"## {re.escape(heading)}.*?(?=\n## )", "", text, count=1, flags=re.S
    )
    assert pruned != text, f"section {heading} not found in {doc}"
    doc.write_text(pruned, encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. --full blocks a critical failure on an *unchanged* document
# ---------------------------------------------------------------------------
def test_full_blocks_critical_failure_on_unchanged_document(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_and_apply(root)

    # 文件清单 is critical check 4; the source directory itself is untouched.
    _drop_section(root / "project_docs" / "src.md", "文件清单")
    refresh, code = sync_project_docs.synchronize_project(root, apply=True)
    assert code == sync_project_docs.EXIT_OK, refresh.get("errors")

    incremental, inc_code = sync_project_docs.synchronize_project(root, apply=False)
    assert inc_code == sync_project_docs.EXIT_OK
    assert incremental["validation"]["blocking_failure_count"] == 0
    assert incremental["validation"]["strict_all_critical"] is False

    full, full_code = sync_project_docs.synchronize_project(
        root, apply=False, force_full=True
    )
    assert full_code == sync_project_docs.EXIT_GATE_FAILED
    validation = full["validation"]
    assert validation["strict_all_critical"] is True
    assert validation["blocking_failure_count"] == 1
    blocked = validation["blocking_failures"][0]
    assert blocked["path"] == "src.md"
    assert blocked["strict_scope"] == "full-critical"
    assert blocked["critical_failed"] == 1
    messages = [error["message"] for error in full["errors"]]
    assert "src.md failed strict full-scope critical validation" in messages


def test_full_keeps_advisory_failures_advisory(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_and_apply(root)

    # A deprecated extra section is advisory only (unknown/extra heading is not a
    # critical check) — it must not block, and neither must an advisory failure.
    doc = root / "project_docs" / "src.md"
    doc.write_text(
        doc.read_text(encoding="utf-8") + "\n## 技术债\n\n无。\n", encoding="utf-8"
    )
    refresh, code = sync_project_docs.synchronize_project(root, apply=True)
    assert code == sync_project_docs.EXIT_OK, refresh.get("errors")

    full, full_code = sync_project_docs.synchronize_project(
        root, apply=False, force_full=True
    )
    assert full_code == sync_project_docs.EXIT_OK, full.get("errors")
    assert full["validation"]["strict_all_critical"] is True
    assert full["validation"]["blocking_failure_count"] == 0


# ---------------------------------------------------------------------------
# 2. first_run must not be faked by --full on an established project
# ---------------------------------------------------------------------------
def test_full_reports_first_run_false_on_established_project(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_and_apply(root)

    full, code = sync_project_docs.synchronize_project(
        root, apply=False, force_full=True
    )
    assert code in (sync_project_docs.EXIT_OK, sync_project_docs.EXIT_GATE_FAILED)
    assert full["first_run"] is False
    assert "first_run_notice" not in full
    assert "full_scope_note" in full
    assert "--full" in full["full_scope_note"]


def test_first_run_still_reported_without_committed_state(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    report, code = sync_project_docs.synchronize_project(
        root, apply=False, force_full=True
    )
    assert code in (sync_project_docs.EXIT_OK, sync_project_docs.EXIT_GATE_FAILED)
    assert report["first_run"] is True
    assert "first_run_notice" in report
    # No committed baseline: --full must not invent strict blocking.
    assert report["validation"]["strict_all_critical"] is False
    assert report["validation"]["blocking_failure_count"] == 0


# ---------------------------------------------------------------------------
# 3. a relocated project explains itself and offers a remedy
# ---------------------------------------------------------------------------
def test_relocated_project_error_names_the_remedy(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_and_apply(root)

    moved = tmp_path / "moved"
    shutil.copytree(root, moved)

    # ``synchronize_project`` raises on a scanner/contract input error; the CLI
    # ``main`` wrapper catches it and emits an ``input-or-operational-error``
    # result with the same message.  The library-level test asserts the message
    # carries the actionable remedy so a clone or rename no longer dead-ends.
    with pytest.raises(scan_dirs.ScanStateError) as exc_info:
        sync_project_docs.synchronize_project(moved, apply=False)
    message = str(exc_info.value)
    assert "different project root" in message
    assert "--full" in message
    assert "_scan_state.json" in message


def test_full_rebinds_a_relocated_project(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_and_apply(root)

    moved = tmp_path / "moved"
    shutil.copytree(root, moved)

    rebind, code = sync_project_docs.synchronize_project(
        moved, apply=True, force_full=True
    )
    assert code == sync_project_docs.EXIT_OK, rebind.get("errors")

    after, after_code = sync_project_docs.synchronize_project(moved, apply=False)
    assert after_code == sync_project_docs.EXIT_OK, after.get("errors")
