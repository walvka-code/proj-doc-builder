# -*- coding: utf-8 -*-
"""v4.4 upgrades: lock-domain retention + root-directory role wording.

Two long-standing annoyances this covers:

* ``%TEMP%/proj-doc-builder-locks`` grew forever — one ``<digest>.lock`` per lock
  target ever seen on the machine, plus one publish-history file per apply. Nothing
  removed them, so directory listings got slow and temp space leaked. The fix adds
  ``prune_lock_domain`` (unheld + old locks, capped history, aged journals) and a
  ``--prune-locks`` mode, plus automatic housekeeping after a successful ``--apply``.
* the repository root described itself as, for example, "Python 脚本目录（1 个脚本）"
  because the role was derived from whatever stray script happened to sit in the root,
  which then read as "仓库根 是 Python 脚本目录" in the very document meant to explain
  the whole project.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import _paths  # noqa: E402

_paths.install(TOOLS)

import gen_docs_from_scaffold as doc_gen  # noqa: E402
import project_docs_contract as contract  # noqa: E402
import sync_project_docs  # noqa: E402

TEST_PROJECT = Path(__file__).resolve().parents[3]


def _age(path: Path, hours: float) -> None:
    stamp = time.time() - hours * 3600.0
    os.utime(path, (stamp, stamp))


def _lock_domain(tmp_path: Path) -> Path:
    parent = tmp_path / "locks"
    parent.mkdir()
    return parent


def _project_lock(domain: Path, root: Path) -> Path:
    digest = contract.project_sync_lock_path(root).stem
    path = domain / f"{digest}.lock"
    path.write_text("", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# lock-domain retention
# ---------------------------------------------------------------------------


def test_prune_drops_unheld_old_locks_and_keeps_fresh_ones(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    domain = _lock_domain(tmp_path)
    stale = domain / "aa11bb22.lock"
    fresh = domain / "cc33dd44.lock"
    for path in (stale, fresh):
        path.write_text("", encoding="utf-8")
    _age(stale, 5)
    protected = _project_lock(domain, root)

    summary = contract.prune_lock_domain(root, lock_parent=domain, history_keep=20)

    assert not stale.exists(), "unheld lock older than the stale window must be dropped"
    assert fresh.exists(), "a lock created just now must survive"
    assert protected.exists(), "the current project's own lock is never pruned"
    assert summary["removed"] == {"lock": 1}
    assert summary["protected"] == [protected.name]
    assert summary["in_use"] == 0


def test_prune_counts_held_lock_as_in_use(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    domain = _lock_domain(tmp_path)
    held = domain / "ee55ff66.lock"
    held.write_text("", encoding="utf-8")
    _age(held, 5)

    # A live holder must be a *separate process*: advisory locks are per-process on
    # Windows, so re-locking from this process would look "free" and prove nothing.
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import sys, time\n"
                f"sys.path.insert(0, {str(TOOLS / 'core')!r})\n"
                "import project_docs_contract as c\n"
                f"lock = c.ExclusiveFileLock({str(held)!r})\n"
                "lock.acquire()\n"
                "print('locked', flush=True)\n"
                "time.sleep(60)\n"
            ),
        ],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "locked"

        summary = contract.prune_lock_domain(root, lock_parent=domain)
        assert held.exists(), "a lock held by a live process must never be removed"
        assert summary["in_use"] == 1
        assert summary["removed"] == {}
    finally:
        child.kill()
        child.wait(timeout=30)

    # once the holder is gone the orphan becomes prunable
    _age(held, 5)
    summary = contract.prune_lock_domain(root, lock_parent=domain)
    assert summary["removed"] == {"lock": 1}
    assert not held.exists()


def test_prune_caps_publish_history_per_digest(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    domain = _lock_domain(tmp_path)
    digest = "abc123"
    for index in range(5):
        path = domain / f"{digest}{contract.COORDINATOR_HISTORY_MARKER}{index}-committed.json"
        path.write_text("{}", encoding="utf-8")
        _age(path, 5 - index)  # index 4 is the newest
    other = domain / f"fff999{contract.COORDINATOR_HISTORY_MARKER}0-committed.json"
    other.write_text("{}", encoding="utf-8")

    summary = contract.prune_lock_domain(root, lock_parent=domain, history_keep=2)

    remaining = sorted(
        p.name for p in domain.iterdir() if contract.COORDINATOR_HISTORY_MARKER in p.name
    )
    assert summary["removed"] == {"history": 3}
    assert len(remaining) == 3, f"two for the busy digest plus one for the other, got {remaining}"
    assert f"{digest}{contract.COORDINATOR_HISTORY_MARKER}4-committed.json" in remaining
    assert f"{digest}{contract.COORDINATOR_HISTORY_MARKER}3-committed.json" in remaining


def test_prune_keeps_recent_journal_but_drops_aged_one(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    domain = _lock_domain(tmp_path)
    recent = domain / f"aaa111{contract.COORDINATOR_JOURNAL_SUFFIX}"
    aged = domain / f"bbb222{contract.COORDINATOR_JOURNAL_SUFFIX}"
    recent.write_text("{}", encoding="utf-8")
    aged.write_text("{}", encoding="utf-8")
    _age(aged, 24 * 30)

    summary = contract.prune_lock_domain(root, lock_parent=domain)

    assert recent.exists(), "a journal inside the recovery window must survive"
    assert not aged.exists(), "a month-old journal is dead weight"
    assert summary["removed"] == {"journal": 1}


def test_prune_never_touches_current_project_journal(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    domain = _lock_domain(tmp_path)
    slots = contract.coordinator_publish_journal_paths(root)
    path = next(iter(slots.values()))
    local = domain / path.name
    local.write_text("{}", encoding="utf-8")
    _age(local, 24 * 30)

    summary = contract.prune_lock_domain(root, lock_parent=domain)

    assert local.exists(), "a pending journal of this project must be resolved, not deleted"
    assert local.name in summary["protected"]


def test_prune_dry_run_reports_without_deleting(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    domain = _lock_domain(tmp_path)
    stale = domain / "dead.lock"
    stale.write_text("", encoding="utf-8")
    _age(stale, 5)

    summary = contract.prune_lock_domain(root, lock_parent=domain, dry_run=True)

    assert stale.exists()
    assert summary["removed"] == {"lock": 1}
    assert summary["dry_run"] is True


def test_prune_missing_domain_is_a_noop(tmp_path: Path) -> None:
    summary = contract.prune_lock_domain(
        tmp_path, lock_parent=tmp_path / "does-not-exist"
    )
    assert summary["scanned"] == 0
    assert summary["removed"] == {}


def test_prune_locks_project_reports_mode(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    report, code = sync_project_docs.prune_locks_project(root, dry_run=True)
    assert code == 0
    assert report["mode"] == "prune-locks"
    assert report["ok"] is True
    assert "lock_domain" in report


def test_prune_locks_cli_dry_run(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    completed = subprocess.run(
        [
            sys.executable,
            str(TOOLS / "pipeline" / "sync_project_docs.py"),
            str(root),
            "--prune-locks",
            "--dry-run",
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["mode"] == "prune-locks"
    assert payload["dry_run"] is True


# ---------------------------------------------------------------------------
# root-directory wording
# ---------------------------------------------------------------------------


def test_directory_role_names_the_repository_root() -> None:
    role = doc_gen._directory_role(
        ["cx3322a.py"],
        ["python_side", "firmware_side", "tools"],
        is_boundary=False,
        is_archive=False,
        profile="standard",
        is_root=True,
    )
    assert role.startswith("仓库根")
    assert "1 个直接文件" in role
    assert "3 个顶层子目录" in role
    assert "Python" not in role, "the root role must not be derived from a stray script"


def test_directory_role_ignores_root_flag_for_nested_directories() -> None:
    role = doc_gen._directory_role(
        ["gen_config_package.py"],
        [],
        is_boundary=False,
        is_archive=False,
        profile="standard",
    )
    assert "仓库根" not in role


def test_root_document_overview_avoids_self_reference(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "cx3322a.py").write_text("VALUE = 1\n", encoding="utf-8")
    scaffold_item = {
        "path": "",
        "doc_path": "project_docs/index.md",
        "change": "new",
        "direct_files": [{"name": "cx3322a.py", "size": 10, "is_py": True}],
        "inventory_files": ["cx3322a.py"],
        "inventory_subdirs": ["src"],
        "direct_subdirectories": ["src"],
        "is_boundary": False,
        "recommended_profile": "standard",
        "profile_basis": "files=1,subdirs=1",
        "precomputed_links": {
            "parent": None,
            "children": [
                {"path": "src", "doc_path": "project_docs/src.md", "relative_link": "src.md"},
            ],
            "tests": None,
        },
    }
    text = doc_gen.generate_document_from_scaffold(scaffold_item, project_root=root)
    overview = text.split("## 概述", 1)[1].split("## 文件清单", 1)[0]
    assert text.splitlines()[0].startswith("# ")
    assert "仓库根" in text.splitlines()[0]
    assert "是项目源码树中的仓库根" not in text
    assert "是项目总入口" in overview
    assert "上游无父模块" in overview


def test_generated_root_document_uses_root_role(tmp_path: Path) -> None:
    """End-to-end: a scaffold whose only root file is a script still says 仓库根."""

    root = tmp_path / "proj"
    (root / "project_docs").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "cx3322a.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "src" / "alpha.py").write_text("def compute(x):\n    return x + 1\n", encoding="utf-8")
    scaffold_path = tmp_path / "scaffold.json"
    scaffold_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "facts_enabled": False,
                "scaffold": [
                    {
                        "path": "",
                        "doc_path": "project_docs/index.md",
                        "change": "new",
                        "direct_files": [{"name": "cx3322a.py", "size": 10, "is_py": True}],
                        "inventory_files": ["cx3322a.py"],
                        "inventory_subdirs": ["src"],
                        "direct_subdirectories": ["src"],
                        "is_boundary": False,
                        "recommended_profile": "standard",
                        "profile_basis": "files=1,subdirs=1",
                        "precomputed_links": {
                            "parent": None,
                            "children": [
                                {
                                    "path": "src",
                                    "doc_path": "project_docs/src.md",
                                    "relative_link": "src.md",
                                }
                            ],
                            "tests": None,
                        },
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    summary = doc_gen.generate_from_scaffold_file(
        scaffold_path,
        project_root=root,
        overwrite=True,
    )
    assert summary.get("ok", False) is True, summary
    first_line = (root / "project_docs" / "index.md").read_text(encoding="utf-8").splitlines()[0]
    assert "仓库根" in first_line
    assert "Python 脚本目录" not in first_line
