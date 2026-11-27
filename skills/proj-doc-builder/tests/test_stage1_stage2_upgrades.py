# -*- coding: utf-8 -*-
"""Tests for Stage 1 & Stage 2 upgrades (config, CLAUDE index budget, phase4 package, fast paths)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import claude_doc_index as indexer
import link_check
import phase4
from phase4 import cas_storage, engine, journal, platform_handles
import phase4_exit
import proj_doc_config
import project_docs_contract as contract
import scan_dirs
import sync_project_docs
import validate_doc

SYNCED = "2026-11-27T12:00:00+00:00"


def _write_doc(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


# ---------------------------------------------------------------------------
# Stage 1.1: proj_doc_config (.projdoc.toml)
# ---------------------------------------------------------------------------


def test_proj_doc_config_defaults_without_file(tmp_path: Path) -> None:
    cfg = proj_doc_config.load_project_config(tmp_path)
    assert cfg.config_path is None
    assert cfg.scan.max_depth == proj_doc_config.DEFAULT_MAX_DEPTH
    assert ".git" in cfg.scan.exclude_names
    assert cfg.claude_index.max_bytes == proj_doc_config.DEFAULT_CLAUDE_MAX_BYTES
    assert cfg.publish.max_history_entries == proj_doc_config.DEFAULT_PUBLISH_MAX_HISTORY


def test_proj_doc_config_loads_toml_and_matches_exclusions(tmp_path: Path) -> None:
    (tmp_path / ".projdoc.toml").write_text(
        """
[scan]
max_depth = 5
exclude_names = ["generated_vectors", "build_out"]
exclude_paths = ["vendor/*", "data/raw"]

[claude_index]
max_bytes = 8192
max_depth = 3
collapse_threshold = 12

[publish]
max_history_entries = 4
""".lstrip(),
        encoding="utf-8",
    )
    cfg = proj_doc_config.load_project_config(tmp_path)
    assert cfg.config_path is not None
    assert cfg.scan.max_depth == 5
    assert "generated_vectors" in cfg.scan.exclude_names
    assert ".git" in cfg.scan.exclude_names
    assert cfg.claude_index.max_bytes == 8192
    assert cfg.claude_index.max_depth == 3
    assert cfg.claude_index.collapse_threshold == 12
    assert cfg.publish.max_history_entries == 4

    assert proj_doc_config.should_exclude_directory("generated_vectors", "a/generated_vectors", config=cfg.scan)
    assert proj_doc_config.should_exclude_directory("sub", "vendor/sub", config=cfg.scan)
    assert proj_doc_config.should_exclude_directory("raw", "data/raw", config=cfg.scan)
    assert not proj_doc_config.should_exclude_directory("src", "src", config=cfg.scan)


def test_proj_doc_config_rejects_invalid_toml(tmp_path: Path) -> None:
    (tmp_path / ".projdoc.toml").write_text("[scan\nbroken", encoding="utf-8")
    with pytest.raises(proj_doc_config.ConfigError):
        proj_doc_config.load_project_config(tmp_path)


def test_scan_dirs_respects_projdoc_toml_exclusions(tmp_path: Path) -> None:
    (tmp_path / ".projdoc.toml").write_text(
        """
[scan]
exclude_names = ["skip_me"]
exclude_paths = ["pkg/ignored_sub"]
""".lstrip(),
        encoding="utf-8",
    )
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "keep.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "pkg" / "ignored_sub").mkdir()
    (tmp_path / "pkg" / "ignored_sub" / "a.py").write_text("y = 2\n", encoding="utf-8")
    (tmp_path / "skip_me").mkdir()
    (tmp_path / "skip_me" / "b.py").write_text("z = 3\n", encoding="utf-8")

    result = scan_dirs.scan_directories(tmp_path)
    paths = {entry["path"] for entry in result}
    assert "pkg" in paths
    assert "pkg/ignored_sub" not in paths
    assert "skip_me" not in paths


# ---------------------------------------------------------------------------
# Stage 1.2: claude_doc_index budget, depth, and folding
# ---------------------------------------------------------------------------


def test_claude_doc_index_folds_wide_branch_within_budget() -> None:
    files = [{"path": "index.md", "title": "index — Root", "status": "✅"}]
    files.append({"path": "progs.md", "title": "progs — Suite", "status": "✅"})
    for i in range(40):
        files.append(
            {
                "path": f"progs/case_{i:02d}.md",
                "title": f"case_{i:02d} — Long Case Description Number {i:02d}",
                "status": "✅",
            }
        )
    manifest = {
        "schema_version": 2,
        "producer": {"name": "proj-doc-builder", "version": "4.0"},
        "last_synced": SYNCED,
        "files": files,
    }
    full = indexer.render_document_tree(manifest)
    budget = 600
    assert len(full.encode("utf-8")) > budget

    folded = indexer.render_document_tree(
        manifest,
        max_bytes=budget,
        collapse_threshold=10,
    )
    assert len(folded.encode("utf-8")) <= budget
    assert "已折叠" in folded
    assert indexer.render_document_tree(manifest, max_bytes=budget, collapse_threshold=10) == folded


# ---------------------------------------------------------------------------
# Stage 1.3: phase4 subpackage re-exports
# ---------------------------------------------------------------------------


def test_phase4_subpackage_exports_resolve() -> None:
    assert phase4.analyze_snapshot is phase4_exit.analyze_snapshot
    assert engine.analyze_snapshot is phase4_exit.analyze_snapshot
    assert journal.recover_pending_transaction is phase4_exit._recover_pending_transaction
    assert platform_handles.fsync_directory is phase4_exit._fsync_directory
    assert cas_storage.text_snapshot is phase4_exit._text_snapshot


# ---------------------------------------------------------------------------
# Stage 2: link_check graph sharing & contract target_paths
# ---------------------------------------------------------------------------


def test_link_check_with_graph_matches_check_links(tmp_path: Path) -> None:
    docs = tmp_path / "project_docs"
    _write_doc(
        docs / "index.md",
        "# index — Root\n\nSee [alpha](alpha.md), [missing](nope.md), and [escape](../outside.md).\n",
    )
    _write_doc(docs / "alpha.md", "# alpha — Module\n\nBack to [index](index.md).\n")

    count1, issues1 = link_check.check_links(docs)
    count2, issues2, inbound, invalid = link_check.check_links_with_graph(docs)

    assert count1 == count2 == 2
    assert issues1 == issues2
    assert "index.md" in inbound.get("alpha.md", set())
    assert "alpha.md" in inbound.get("index.md", set())
    assert len(invalid) == 1


def test_contract_load_manifest_target_paths_verifies_only_target(tmp_path: Path) -> None:
    docs = tmp_path / "project_docs"
    _write_doc(docs / "index.md", "# index — Root\n")
    _write_doc(docs / "alpha.md", "# alpha — Module\n")
    _write_doc(docs / "beta.md", "# beta — Other\n")

    manifest = contract.build_manifest(docs, last_synced=SYNCED)
    (docs / contract.MANIFEST_FILENAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Tamper with beta.md only
    _write_doc(docs / "beta.md", "# beta — Tampered\n")

    # Full load must detect beta.md tampering
    with pytest.raises(contract.ManifestValidationError):
        contract.load_manifest(docs, verify_files=True, verify_complete_set=True)

    # Targeted load of alpha.md succeeds in O(1) without touching beta.md
    loaded = contract.load_manifest(
        docs,
        verify_files=True,
        verify_complete_set=False,
        target_paths=("alpha.md",),
    )
    assert loaded["schema_version"] == 2

    # Targeted load of beta.md still fails closed
    with pytest.raises(contract.ManifestValidationError):
        contract.load_manifest(
            docs,
            verify_files=True,
            verify_complete_set=False,
            target_paths=("beta.md",),
        )


# ---------------------------------------------------------------------------
# Stage 2: validate_doc virtual source inventory & sync history pruning
# ---------------------------------------------------------------------------


def test_validate_doc_accepts_virtual_source_inventory(tmp_path: Path) -> None:
    docs = tmp_path / "project_docs"
    doc_path = docs / "empty_mod.md"
    _write_doc(
        doc_path,
        "\n".join(
            [
                "<!-- profile: placeholder -->",
                "<!-- status: ⬜ -->",
                "",
                "# empty_mod — Placeholder Module",
                "",
                "[project_docs](index.md) / empty_mod",
                "",
                "## 概述",
                "",
                "该目录当前为空占位目录，等待后续实现。",
                "",
            ]
        ),
    )
    _write_doc(docs / "index.md", "# index — Root\n")

    # Pass a non-existent source_dir path under project_root with an explicit virtual inventory.
    virtual_source = tmp_path / "empty_mod"
    assert not virtual_source.exists()
    report = validate_doc.validate_doc(
        doc_path,
        virtual_source,
        project_docs_dir=docs,
        project_root=tmp_path,
        source_inventory=((), ()),
    )
    assert report["error_code"] is None
    assert report["profile"] == "placeholder"


def test_extract_virtual_source_inventories_and_collision_detection() -> None:
    good = {
        "snapshot": {
            "directories": [
                {
                    "path": "pkg",
                    "snapshot": {
                        "child_directories": ["sub"],
                        "files": [{"name": "a.py"}],
                    },
                }
            ]
        }
    }
    inv = sync_project_docs._extract_virtual_source_inventories(good)
    assert inv["pkg"] == (("a.py",), ("sub",))

    bad = {
        "snapshot": {
            "directories": [
                {
                    "path": "pkg",
                    "snapshot": {
                        "child_directories": ["same"],
                        "files": [{"name": "same"}],
                    },
                }
            ]
        }
    }
    with pytest.raises(sync_project_docs.SyncInputError, match="collision"):
        sync_project_docs._extract_virtual_source_inventories(bad)


def test_prune_publish_history_respects_config_limit(tmp_path: Path) -> None:
    (tmp_path / ".projdoc.toml").write_text(
        "[publish]\nmax_history_entries = 2\n",
        encoding="utf-8",
    )
    docs = tmp_path / "project_docs"
    docs.mkdir()
    paths = sync_project_docs.ProjectPaths(
        root=tmp_path,
        docs_root=docs,
        claude_path=tmp_path / "CLAUDE.md",
        manifest_path=docs / "_manifest.json",
        scan_state_path=docs / ".scan_state.json",
        root_identity=(0, 0),
        docs_root_identity=(0, 0),
    )
    journal_path = sync_project_docs._publish_journal_path(paths)
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    prefix = f"{journal_path.stem}{sync_project_docs._PUBLISH_HISTORY_MARKER}"

    created: list[Path] = []
    for i in range(5):
        f = journal_path.parent / f"{prefix}20261127T00000{i}Z-id{i}.json"
        f.write_text("{}", encoding="utf-8")
        os.utime(f, (1_700_000_000 + i * 10, 1_700_000_000 + i * 10))
        created.append(f)

    sync_project_docs._prune_publish_history(paths, created[-1])
    remaining = sorted(p.name for p in journal_path.parent.glob(f"{prefix}*.json"))
    assert len(remaining) == 2
    assert created[-1].name in remaining
    assert created[-2].name in remaining


def test_scan_dirs_mtime_cache_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".projdoc.toml").write_text(
        "[scan]\nuse_mtime_cache = true\n",
        encoding="utf-8",
    )
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    target_file = pkg / "a.py"
    target_file.write_text("x = 1\n", encoding="utf-8")

    first = scan_dirs.build_candidate_state(tmp_path)

    real_open = os.open

    def guarded_open(path: object, *args: object, **kwargs: object) -> int:
        if Path(str(path)).name == "a.py":
            raise AssertionError("mtime cache should avoid reopening unchanged a.py")
        return real_open(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", guarded_open)
    second = scan_dirs.build_candidate_state(
        tmp_path, previous=first, incremental=True
    )
    assert "pkg" in second["changes"]["unchanged"]
    assert second["changes"]["modified"] == []


def test_validate_doc_audit_inventory_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "a.py").write_text("a = 1\n", encoding="utf-8")
    (pkg / "b.py").write_text("b = 2\n", encoding="utf-8")

    docs = tmp_path / "project_docs"
    docs.mkdir()
    doc_path = docs / "pkg.md"
    doc_path.write_text(
        "# pkg\n\n## 文件清单\n\n| 文件 | 说明 |\n|---|---|\n"
        "| `a.py` | a |\n| `ghost.py` | g |\n",
        encoding="utf-8",
    )

    rc = validate_doc.main(["--audit-inventory", str(tmp_path), "--json"])
    assert rc == validate_doc.EXIT_VALIDATION_FAILED
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["audited_docs"] == 1
    assert payload["issue_count"] == 1
    assert payload["issues"][0]["missing"] == ["b.py"]
    assert payload["issues"][0]["extra"] == ["ghost.py"]

    doc_path.write_text(
        "# pkg\n\n## 文件清单\n\n| 文件 | 说明 |\n|---|---|\n"
        "| `a.py` | a |\n| `b.py` | b |\n",
        encoding="utf-8",
    )
    rc_ok = validate_doc.main(["--audit-inventory", str(tmp_path), "--json"])
    assert rc_ok == validate_doc.EXIT_OK
    payload_ok = json.loads(capsys.readouterr().out)
    assert payload_ok["ok"] is True
    assert payload_ok["issue_count"] == 0

