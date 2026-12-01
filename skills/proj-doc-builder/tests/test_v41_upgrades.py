# -*- coding: utf-8 -*-
"""Comprehensive tests for v4.1 upgrades (all 20 items from real-world feedback)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import claude_doc_index
import proj_doc_config
import project_docs_contract as contract
import scan_dirs
import sync_project_docs
import validate_doc

SYNCED = "2026-11-27T12:00:00+00:00"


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
        parts.append(f"<!-- AUTO-GENERATED v3.0: {name} START -->\n{body}<!-- AUTO-GENERATED v3.0: {name} END -->\n")
    return "\n".join(parts)


def _make_minimal_valid_doc(
    title: str,
    *,
    role_text: str = "本模块 `alpha.py` 属于核心计算组件，上游依赖 `config.py` 输入配置，下游输出给调用方。",
    files_rows: list[tuple[str, str]] | None = None,
    subdir_rows: list[tuple[str, str]] | None = None,
    symbol_rows: list[tuple[str, str, str]] | None = None,
    extra_links: str = "",
) -> str:
    lines = [
        f"# {title} — 模块说明",
        "",
        "## 系统角色",
        "",
        role_text,
        "",
        "## 文件清单",
        "",
        "| 文件 | 说明 |",
        "|------|------|",
    ]
    for fn, desc in files_rows or [("alpha.py", "核心逻辑实现")]:
        lines.append(f"| `{fn}` | {desc} |")
    if subdir_rows is not None:
        lines.extend(["", "## 子目录", "", "| 目录 | 说明 |", "|------|------|"])
        for sub, desc in subdir_rows:
            lines.append(f"| [{sub}]({sub}.md) | {desc} |")
    if symbol_rows is not None:
        lines.extend(
            [
                "",
                "## 关键符号",
                "",
                "| 符号 | 位置 | 说明 |",
                "|------|------|------|",
            ]
        )
        for sym, loc, desc in symbol_rows:
            lines.append(f"| `{sym}` | `{loc}` | {desc} |")
    lines.extend(
        [
            "",
            "## 依赖关系",
            "",
            "- 上游：`config.py`",
            "- 下游：上层调用方",
        ]
    )
    if extra_links:
        lines.extend(["", extra_links])
    lines.extend(["", f"<!-- Last synced: {SYNCED} by proj-doc-builder v4.1 -->", ""])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# #1: --init one-shot initialization with heuristic exclusion suggestions
# ---------------------------------------------------------------------------


def test_init_project_creates_docs_and_heuristic_config(tmp_path: Path) -> None:
    _write(tmp_path / "src" / "app.py", "def run():\n    return 1\n")
    _write(tmp_path / "work" / "reports" / "r1.json", "{}\n")
    # >100 direct files
    big_dir = tmp_path / "bulk_assets"
    big_dir.mkdir()
    for i in range(105):
        (big_dir / f"item_{i:03d}.dat").write_text("x", encoding="utf-8")
    # High data ratio (>=80% .json/.md) with no code
    data_dir = tmp_path / "session_dumps"
    data_dir.mkdir()
    for i in range(12):
        (data_dir / f"dump_{i:02d}.json").write_text("{}", encoding="utf-8")

    result, exit_code = sync_project_docs.init_project(tmp_path)
    assert exit_code == sync_project_docs.EXIT_OK
    assert result["ok"] is True
    assert result["project_docs_created"] is True
    assert result["config_created"] is True
    assert (tmp_path / "project_docs").is_dir()
    cfg_text = (tmp_path / ".projdoc.toml").read_text(encoding="utf-8")
    suggested_paths = {item["path"] for item in result["suggested_excludes"]}
    assert "work/reports" in suggested_paths
    assert "bulk_assets" in suggested_paths
    assert "session_dumps" in suggested_paths
    assert "src" not in suggested_paths
    assert 'strict_config = false' in cfg_text

    # Re-running --init is idempotent and preserves existing .projdoc.toml
    result2, exit_code2 = sync_project_docs.init_project(tmp_path)
    assert exit_code2 == sync_project_docs.EXIT_OK
    assert result2["project_docs_created"] is False
    assert result2["config_created"] is False


def test_init_project_creates_the_six_marker_claude_md(tmp_path: Path) -> None:
    """``--init`` must leave the project ready for a dry-run.

    Without a root CLAUDE.md the very next ``sync_project_docs.py --dry-run`` fails
    with "root CLAUDE.md cannot be resolved", so init has to scaffold it.
    """
    _write(tmp_path / "src" / "app.py", "def run():\n    return 1\n")

    result, exit_code = sync_project_docs.init_project(tmp_path)
    assert exit_code == sync_project_docs.EXIT_OK
    assert result["claude_md_created"] is True
    claude_path = tmp_path / "CLAUDE.md"
    assert claude_path.is_file()
    text = claude_path.read_text(encoding="utf-8")
    for section in claude_doc_index.REQUIRED_SECTIONS:
        assert claude_doc_index.section_start(section) in text
        assert claude_doc_index.section_end(section) in text
    # The skeleton must satisfy the index writer's own contract.
    claude_doc_index.validate_required_sections(text)

    # A second run preserves the file, including anything the user appended.
    claude_path.write_text(text + "\n用户补充\n", encoding="utf-8")
    result2, exit_code2 = sync_project_docs.init_project(tmp_path)
    assert exit_code2 == sync_project_docs.EXIT_OK
    assert result2["claude_md_created"] is False
    assert "用户补充" in claude_path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# #4 & #5: recommended_profile alignment & validator-aligned scaffold inventory
# ---------------------------------------------------------------------------


def test_placeholder_directory_alignment_and_scaffold_inventory(tmp_path: Path) -> None:
    # 0 files + 1 subdir => standard (NOT placeholder), matching validate_doc
    assert proj_doc_config.is_placeholder_directory([], ["child"]) is False
    assert proj_doc_config.is_placeholder_directory(["__init__.py"], ["child"]) is False
    assert proj_doc_config.is_placeholder_directory([], []) is True
    assert proj_doc_config.is_placeholder_directory(["__init__.py"], []) is True

    _write(tmp_path / "CLAUDE.md", _make_valid_claude_md())
    _write(tmp_path / "standard_data" / "NIST" / "sha2" / "vec.txt", "abc\n")
    _write(tmp_path / "standard_data" / "NIST" / ".hidden_meta", "secret\n")
    _write(tmp_path / "empty_pkg" / "__init__.py", "")
    (tmp_path / "project_docs").mkdir()

    report, _ = sync_project_docs.synchronize_project(tmp_path, apply=False)
    scaffold_by_path = {
        item["path"]: item for item in report["scan"]["worklist"]["scaffold"]
    }

    nist = scaffold_by_path["standard_data/NIST"]
    assert nist["recommended_profile"] == "standard"
    assert nist["profile_basis"]["subdirs"] == 1
    assert nist["inventory_files"] == []
    assert ".hidden_meta" not in nist["inventory_files"]
    assert nist["inventory_subdirs"] == ["sha2"]

    empty_pkg = scaffold_by_path["empty_pkg"]
    assert empty_pkg["recommended_profile"] == "placeholder"
    assert empty_pkg["profile_basis"]["has_init_py"] is True


# ---------------------------------------------------------------------------
# #6: boundary directory skips check_4_subdir_table
# ---------------------------------------------------------------------------


def test_boundary_directory_skips_check_4(tmp_path: Path) -> None:
    _write(tmp_path / "CLAUDE.md", "# Root\n")
    _write(tmp_path / "firmware" / "CLAUDE.md", "# Subproject boundary\n")
    _write(tmp_path / "firmware" / "main.c", "int main(void) { return 0; }\n")
    _write(tmp_path / "firmware" / "drivers" / "uart.c", "void uart(void) {}\n")

    doc = _write(
        tmp_path / "project_docs" / "firmware.md",
        _make_minimal_valid_doc(
            "firmware",
            role_text="本模块 `main.c` 为芯片固件边界子项目入口，上游接收构建系统参数，下游驱动硬件外设。",
            files_rows=[("CLAUDE.md", "子项目入口说明"), ("main.c", "固件入口")],
            subdir_rows=None,  # No 子目录 section on boundary dir
        ),
    )

    res = validate_doc.validate_doc(
        doc,
        tmp_path / "firmware",
        project_docs_dir=tmp_path / "project_docs",
        project_root=tmp_path,
    )
    check4 = next(c for c in res["checks"] if c["id"] == 4)
    assert check4["result"] == "N/A"
    assert "boundary" in check4["detail"]


# ---------------------------------------------------------------------------
# #7 & #8: AST symbol extraction (no function locals, includes imports/methods)
#          and pure re-export __init__.py package handling
# ---------------------------------------------------------------------------


def test_ast_symbols_exclude_function_locals_and_include_reexports(tmp_path: Path) -> None:
    src = _write(
        tmp_path / "pkg" / "core.py",
        """
from .helper import exported_helper as alias_helper

TOP_CONST = 42

class Engine:
    def run_step(self):
        local_var = 1
        another_local = 2
        return local_var + another_local

def compute(x):
    temp_a = x + 1
    temp_b = temp_a * 2
    return temp_b
""".lstrip(),
    )
    symbols = validate_doc._extract_ast_symbols(src)
    assert "TOP_CONST" in symbols
    assert "Engine" in symbols
    assert "run_step" in symbols
    assert "compute" in symbols
    assert "alias_helper" in symbols
    # Function-local variables must NOT be extracted as symbols (#8)
    assert "local_var" not in symbols
    assert "another_local" not in symbols
    assert "temp_a" not in symbols
    assert "temp_b" not in symbols


def test_pure_reexport_init_package_passes_check_6(tmp_path: Path) -> None:
    _write(
        tmp_path / "reexport_pkg" / "__init__.py",
        "from .a import Foo\nfrom .b import Bar\n",
    )
    _write(tmp_path / "reexport_pkg" / "sub" / "a.py", "class Foo:\n    pass\n")
    _write(tmp_path / "project_docs" / "reexport_pkg" / "sub.md", "# sub\n")
    doc = _write(
        tmp_path / "project_docs" / "reexport_pkg.md",
        _make_minimal_valid_doc(
            "reexport_pkg",
            role_text="本模块 `__init__.py` 聚合子包导出接口，上游供外部调用，下游委托 `sub` 实现。",
            files_rows=[("__init__.py", "包导出入口")],
            subdir_rows=[("reexport_pkg/sub", "子模块")],
            symbol_rows=None,
        ),
    )
    res = validate_doc.validate_doc(
        doc,
        tmp_path / "reexport_pkg",
        project_docs_dir=tmp_path / "project_docs",
        project_root=tmp_path,
    )
    check6 = next(c for c in res["checks"] if c["id"] == 6)
    assert check6["result"] == "N/A"
    assert "re-export" in check6["detail"]


# ---------------------------------------------------------------------------
# #9 & #10: Configurable check_3 terms + backtick entities, phrase BANNED_WORDS
# ---------------------------------------------------------------------------


def test_check_3_configurable_terms_and_banned_words_phrases(tmp_path: Path) -> None:
    # BANNED_WORDS should not contain 30+ char sentences (#10)
    assert all(len(phrase) < 25 for phrase in validate_doc.BANNED_WORDS)

    _write(
        tmp_path / ".projdoc.toml",
        """
[validation]
architecture_terms = ["硬件测试夹具"]
relation_terms = ["下发给"]
""".lstrip(),
    )
    _write(tmp_path / "rig" / "driver.py", "def send():\n    pass\n")
    doc = _write(
        tmp_path / "project_docs" / "rig.md",
        _make_minimal_valid_doc(
            "rig",
            role_text=(
                "该目录作为硬件测试夹具，负责封装串口与协议控制流程，"
                "把 `driver.py` 中构造的测试帧按既定时序下发给目标芯片验证板。"
            ),
            files_rows=[("driver.py", "驱动")],
        ),
    )
    cfg = proj_doc_config.load_project_config(tmp_path)
    res = validate_doc.validate_doc(
        doc,
        tmp_path / "rig",
        project_docs_dir=tmp_path / "project_docs",
        project_root=tmp_path,
        project_config=cfg,
    )
    check3 = next(c for c in res["checks"] if c["id"] == 3)
    assert check3["result"] == "PASS"


# ---------------------------------------------------------------------------
# #12 & #19: expected_failures whitelist -> known_issues, validation.by_check
# ---------------------------------------------------------------------------


def test_expected_failures_whitelist_and_by_check_aggregation(tmp_path: Path) -> None:
    _write(tmp_path / "CLAUDE.md", _make_valid_claude_md())
    _write(
        tmp_path / ".projdoc.toml",
        """
[[validation.expected_failures]]
path = "pkg.md"
check_id = 6
reason = "legacy generated symbols"
review_date = "2026-12-31"
""".lstrip(),
    )
    _write(tmp_path / "pkg" / "__init__.py", "")
    _write(
        tmp_path / "pkg" / "big.py",
        "def f1():\n    pass\ndef f2():\n    pass\ndef f3():\n    pass\n",
    )
    # Missing 关键符号 table => check_6 would normally fail, but is whitelisted
    _write(
        tmp_path / "project_docs" / "pkg.md",
        _make_minimal_valid_doc(
            "pkg",
            role_text="本模块 `big.py` 负责核心计算逻辑与数据转换，上游读取配置参数，下游向调用层返回标准化计算结果。",
            files_rows=[("__init__.py", "包初始化"), ("big.py", "核心脚本")],
            symbol_rows=None,
        ),
    )
    cfg = proj_doc_config.load_project_config(tmp_path)
    res = validate_doc.validate_doc(
        tmp_path / "project_docs" / "pkg.md",
        tmp_path / "pkg",
        project_docs_dir=tmp_path / "project_docs",
        project_root=tmp_path,
        project_config=cfg,
    )
    check6 = next(c for c in res["checks"] if c["id"] == 6)
    assert check6["result"] == "KNOWN_ISSUE"
    assert res["known_issue_count"] == 1
    assert res["known_issues"][0]["check_id"] == 6

    report, _ = sync_project_docs.synchronize_project(tmp_path, apply=False)
    val = report["validation"]
    assert "by_check" in val
    assert isinstance(val["by_check"], dict)
    assert val["known_issue_count"] >= 1

    # v4.5: the aggregate must cover every check id the validator declares
    # (1-12), not the stale 1-9 range, otherwise advisory failures vanish.
    expected_ids = {str(check_id) for check_id, *_rest in validate_doc.CHECKS}
    assert set(val["by_check"]) == expected_ids
    assert {"10", "11", "12"} <= set(val["by_check"])


# ---------------------------------------------------------------------------
# #2, #3, #11, #17: summary, first_run, scaffold-dump, diff
# ---------------------------------------------------------------------------


def test_summary_first_run_scaffold_dump_and_diff(tmp_path: Path) -> None:
    _write(tmp_path / "CLAUDE.md", _make_valid_claude_md())
    _write(tmp_path / "src" / "main.py", "def main():\n    return 0\n")
    _write(
        tmp_path / "project_docs" / "index.md",
        _make_minimal_valid_doc(
            "index",
            role_text="项目根目录 `index.md` 汇总 `src` 组件，上游对接开发者，下游索引子模块。",
            files_rows=[],
            subdir_rows=[("src", "源码目录")],
        ),
    )
    _write(
        tmp_path / "project_docs" / "src.md",
        _make_minimal_valid_doc(
            "src",
            role_text="本模块 `main.py` 为应用入口，上游接收 CLI 参数，下游调度核心逻辑。",
            files_rows=[("main.py", "入口脚本")],
        ),
    )
    dump_file = tmp_path / "out" / "scaffold.json"
    report, _ = sync_project_docs.synchronize_project(
        tmp_path,
        apply=False,
        include_diff=True,
        scaffold_dump=dump_file,
    )
    # #3: first_run flag + notice
    assert report["first_run"] is True
    assert "first_run_notice" in report

    # #2: compact summary
    summary = sync_project_docs.build_dry_run_summary(report)
    assert summary["total_worklist_directories"] >= 2
    assert "top_level_distribution" in summary
    assert "profile_distribution" in summary
    assert "direct_files_distribution" in summary

    # #11: scaffold dump
    assert dump_file.is_file()
    dumped = json.loads(dump_file.read_text(encoding="utf-8"))
    assert isinstance(dumped["scaffold"], list)
    assert len(dumped["scaffold"]) >= 2

    # #17: diff
    assert "diff" in report
    assert "manifest_changes" in report["diff"]
    assert report["diff"]["manifest_changes"]["added_count"] == 2


# ---------------------------------------------------------------------------
# #13 & #14: doc_contract_version, --upgrade-plan, --migrate-manifest
# ---------------------------------------------------------------------------


def test_doc_contract_version_upgrade_plan_and_migrate_manifest(tmp_path: Path) -> None:
    _write(tmp_path / "CLAUDE.md", _make_valid_claude_md())
    docs = tmp_path / "project_docs"
    _write(docs / "index.md", "# index — Root\n\nContent.\n")
    manifest = contract.build_manifest(docs, last_synced=SYNCED)
    assert manifest["files"][0]["doc_contract_version"] == contract.DOC_CONTRACT_VERSION
    assert (
        manifest["files"][0]["generator"]
        == f"{contract.DEFAULT_PRODUCER_NAME}/{contract.DEFAULT_PRODUCER_VERSION}"
    )

    # Simulate an older v4.0 manifest without doc_contract_version
    legacy_manifest = json.loads(json.dumps(manifest))
    del legacy_manifest["files"][0]["doc_contract_version"]
    del legacy_manifest["files"][0]["generator"]
    orig_sha = legacy_manifest["files"][0]["sha256"]
    contract.write_manifest(docs / contract.MANIFEST_FILENAME, legacy_manifest, use_lock=False)

    # #13: upgrade-plan reports legacy document without modifying anything
    plan, code = sync_project_docs.upgrade_plan_project(tmp_path)
    assert code == sync_project_docs.EXIT_OK
    assert plan["needs_upgrade_count"] == 1
    assert plan["documents_needing_upgrade"][0]["current_version"] == "legacy"

    # #14: migrate-manifest updates metadata in-place without changing sha256
    mig_res, mig_code = sync_project_docs.migrate_manifest_project(tmp_path)
    assert mig_code == sync_project_docs.EXIT_OK
    assert mig_res["migration"]["updated_entries"] == 1

    reloaded = contract.load_manifest(docs, verify_files=True)
    assert reloaded["files"][0]["sha256"] == orig_sha
    assert reloaded["files"][0]["doc_contract_version"] == contract.DOC_CONTRACT_VERSION

    # After migration, upgrade-plan reports 0 needing upgrade
    plan2, _ = sync_project_docs.upgrade_plan_project(tmp_path)
    assert plan2["needs_upgrade_count"] == 0


# ---------------------------------------------------------------------------
# #15 & #20: scanner_version upgrade guard & doc_hash_cache in scan_state
# ---------------------------------------------------------------------------


def test_scanner_version_and_doc_hash_cache(tmp_path: Path) -> None:
    _write(tmp_path / "pkg" / "a.py", "x = 1\n")
    candidate = scan_dirs.build_candidate_state(tmp_path)
    assert candidate["scanner_version"] == scan_dirs.SCANNER_VERSION

    committed = {
        **candidate,
        "state_role": "committed",
        "committed_at": SYNCED,
        "directories": candidate["snapshot"]["directories"],
        "total": candidate["full_total"],
        "manifest_generation_id": "a" * 64,
        "doc_hash_cache": {"pkg.md": "b" * 64},
    }
    validated = scan_dirs.validate_scan_state_v2(committed)
    assert validated["scanner_version"] == scan_dirs.SCANNER_VERSION
    assert validated["doc_hash_cache"] == {"pkg.md": "b" * 64}

    # Older scanner_version triggers _scanner_version_changed == True
    old_baseline = {
        "schema_version": 2,
        "scanner_version": "2.0",
    }
    assert sync_project_docs._scanner_version_changed(old_baseline) is True
    assert sync_project_docs._scanner_version_changed(validated) is False


# ---------------------------------------------------------------------------
# #16: .projdoc.toml unknown keys warn by default, fail when strict_config=true
# ---------------------------------------------------------------------------


def test_projdoc_config_unknown_keys_warn_vs_strict(tmp_path: Path) -> None:
    _write(
        tmp_path / ".projdoc.toml",
        """
future_top_key = 123

[scan]
exlude_paths = ["typo/*"]
""".lstrip(),
    )
    cfg = proj_doc_config.load_project_config(tmp_path)
    assert cfg.strict_config is False
    assert len(cfg.warnings) >= 2
    assert any("future_top_key" in w for w in cfg.warnings)
    assert any("exlude_paths" in w for w in cfg.warnings)

    _write(
        tmp_path / ".projdoc.toml",
        """
strict_config = true
future_top_key = 123
""".lstrip(),
    )
    with pytest.raises(proj_doc_config.ConfigError):
        proj_doc_config.load_project_config(tmp_path)


def test_expected_failures_accepts_v4_5_advisory_check_ids(tmp_path: Path) -> None:
    """``check_id`` must accept the v4.5 advisory checks 10/11/12, not just 1..9."""
    _write(
        tmp_path / ".projdoc.toml",
        """
[[validation.expected_failures]]
path = "pkg.md"
check_id = 10
reason = "数据与状态 section not yet filled"
review_date = "2026-12-01"

[[validation.expected_failures]]
path = "pkg.md"
check_id = 12
reason = "变更与迁移注意 section deferred"
""".lstrip(),
    )
    cfg = proj_doc_config.load_project_config(tmp_path)
    ids = {rule.check_id for rule in cfg.validation.expected_failures}
    assert ids == {10, 12}

    # 13 is still out of range
    _write(
        tmp_path / ".projdoc.toml",
        """
[[validation.expected_failures]]
path = "x.md"
check_id = 13
reason = "too far"
""".lstrip(),
    )
    with pytest.raises(proj_doc_config.ConfigError):
        proj_doc_config.load_project_config(tmp_path)


# ---------------------------------------------------------------------------
# #18: legacy 2-arg _file_snapshot monkeypatch compatibility
# ---------------------------------------------------------------------------


def test_scan_dirs_legacy_two_arg_file_snapshot_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path / "pkg" / "mod.py", "def ok():\n    return True\n")
    orig = scan_dirs._file_snapshot
    called: list[str] = []

    def two_arg_wrapper(entry: Path, scan_root: Path) -> dict[str, Any]:
        called.append(entry.name)
        return orig(entry, scan_root)

    monkeypatch.setattr(scan_dirs, "_file_snapshot", two_arg_wrapper)
    result = scan_dirs.scan_directories(tmp_path)
    assert any(item["path"] == "pkg" for item in result)
    assert "mod.py" in called
