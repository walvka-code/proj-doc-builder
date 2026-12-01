# -*- coding: utf-8 -*-
"""Comprehensive tests for v4.2 upgrades (all 11 items A1-D1 from real-world feedback)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import gen_docs_from_scaffold as doc_gen
import project_docs_contract as contract
import sync_project_docs
import validate_doc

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
    """Create a small project and generate valid docs via the 4-step workflow."""
    root = tmp_path / "proj"
    root.mkdir()
    _write(root / "CLAUDE.md", _make_valid_claude_md())
    _write(root / "src" / "alpha.py", '"""Alpha module."""\n\ndef compute(x):\n    return x + 1\n')
    _write(root / "src" / "beta.py", '"""Beta module."""\n\nclass Runner:\n    pass\n')
    _write(root / "archive" / "old.txt", "legacy record\n")
    (root / "project_docs").mkdir()
    return root


def _generate_all_docs(root: Path, *, overwrite: bool = True) -> Path:
    scaffold_file = root / "scaffold.json"
    _, code = sync_project_docs.synchronize_project(
        root,
        apply=False,
        force_full=True,
        scaffold_dump=scaffold_file,
    )
    assert code in (sync_project_docs.EXIT_OK, sync_project_docs.EXIT_GATE_FAILED)
    doc_gen.generate_from_scaffold_file(
        scaffold_file,
        root,
        overwrite=overwrite,
        timestamp=SYNCED,
    )
    scaffold_file.unlink(missing_ok=True)
    return root


# ---------------------------------------------------------------------------
# A1: doc_contract_version preserved for unchanged sha256 across --apply
# ---------------------------------------------------------------------------
def test_a1_apply_preserves_old_doc_contract_version_for_unchanged_docs(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_all_docs(root)

    # First apply creates manifest v2
    report1, code1 = sync_project_docs.synchronize_project(root, apply=True)
    assert code1 == sync_project_docs.EXIT_OK
    assert report1["ok"] is True

    # Simulate legacy manifest where all docs were generated under v4.0
    manifest_path = root / "project_docs" / "_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        entry["doc_contract_version"] = "4.0"
        entry["generator"] = "proj-doc-builder/4.0"
    manifest_path.write_text(contract.stable_json_dumps(manifest), encoding="utf-8")

    # Modify ONLY archive.md (new sha256), leave src.md and index.md untouched
    archive_doc = root / "project_docs" / "archive.md"
    archive_doc.write_text(
        archive_doc.read_text(encoding="utf-8").replace(
            "仅供追溯参考。", "仅供追溯与审计参考。"
        ),
        encoding="utf-8",
    )

    report2, code2 = sync_project_docs.synchronize_project(root, apply=True)
    assert code2 == sync_project_docs.EXIT_OK

    updated_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_path = {e["path"]: e for e in updated_manifest["files"]}
    # Unchanged docs MUST retain 4.0; modified doc gets current DOC_CONTRACT_VERSION (4.1)
    assert by_path["src.md"]["doc_contract_version"] == "4.0"
    assert by_path["index.md"]["doc_contract_version"] == "4.0"
    assert by_path["archive.md"]["doc_contract_version"] == contract.DOC_CONTRACT_VERSION

    # --upgrade-plan must accurately report the 2 remaining 4.0 docs
    plan, plan_code = sync_project_docs.upgrade_plan_project(root)
    assert plan_code == sync_project_docs.EXIT_OK
    assert plan["needs_upgrade_count"] == 2
    assert sorted(d["path"] for d in plan["documents_needing_upgrade"]) == [
        "index.md",
        "src.md",
    ]


# ---------------------------------------------------------------------------
# A2: --migrate-manifest --dry-run is reachable via CLI
# ---------------------------------------------------------------------------
def test_a2_migrate_manifest_dry_run_cli_reachable(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_all_docs(root)
    _, code = sync_project_docs.synchronize_project(root, apply=True)
    assert code == sync_project_docs.EXIT_OK

    manifest_path = root / "project_docs" / "_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        entry.pop("doc_contract_version", None)
    before_bytes = contract.stable_json_dumps(manifest)
    manifest_path.write_text(before_bytes, encoding="utf-8")

    exit_code = sync_project_docs.main(
        [str(root), "--migrate-manifest", "--dry-run", "--json"]
    )
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert exit_code == sync_project_docs.EXIT_OK
    assert payload["mode"] == "migrate-manifest"
    assert payload["migration"]["dry_run"] is True
    assert payload["migration"]["wrote"] is False
    assert payload["migration"]["updated_entries"] == len(manifest["files"])
    # Disk untouched in dry-run
    assert manifest_path.read_text(encoding="utf-8") == before_bytes


# ---------------------------------------------------------------------------
# A3: --apply creates backup snapshot & --restore rolls back
# ---------------------------------------------------------------------------
def test_a3_apply_backup_and_restore(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_all_docs(root)

    report1, code1 = sync_project_docs.synchronize_project(root, apply=True)
    assert code1 == sync_project_docs.EXIT_OK
    assert report1["publish"].get("backup_path") is not None

    src_doc = root / "project_docs" / "src.md"
    original_src_text = src_doc.read_text(encoding="utf-8")

    # Overwrite src.md and apply again -> backup captures original_src_text before apply?
    # Note: backup captures pre-apply state of the 2nd apply (which has modified src.md),
    # whereas the 1st apply's backup captured the pre-1st-apply state.
    # Let's test restoring the 2nd apply's backup after a 3rd mutation!
    _write(root / "src" / "gamma.py", "def g():\n    return 3\n")
    _generate_all_docs(root)
    modified_src_text = src_doc.read_text(encoding="utf-8")
    assert modified_src_text != original_src_text

    report2, code2 = sync_project_docs.synchronize_project(root, apply=True)
    assert code2 == sync_project_docs.EXIT_OK
    backup_path = report2["publish"].get("backup_path")
    assert backup_path is not None
    assert (root / backup_path / "_backup_meta.json").is_file()

    # Now corrupt src.md and add a stray doc, then --restore
    src_doc.write_text("# CORRUPTED\n", encoding="utf-8")
    stray_doc = root / "project_docs" / "stray.md"
    stray_doc.write_text("# STRAY\n", encoding="utf-8")

    # Dry-run restore does not touch disk
    dry_res, dry_code = sync_project_docs.restore_project(root, dry_run=True)
    assert dry_code == sync_project_docs.EXIT_OK
    assert dry_res["dry_run"] is True
    assert "stray.md" in dry_res["removed_documents"]
    assert src_doc.read_text(encoding="utf-8") == "# CORRUPTED\n"

    # Real restore restores exact snapshot and removes stray.md
    res, res_code = sync_project_docs.restore_project(root, dry_run=False)
    assert res_code == sync_project_docs.EXIT_OK
    assert res["dry_run"] is False
    assert not stray_doc.exists()
    assert src_doc.read_text(encoding="utf-8") == modified_src_text


# ---------------------------------------------------------------------------
# B1: STATUS_ICONS includes 📦 and ❓
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("status_line", ["📦 历史存档 — 归档数据快照。", "❓ 未知 — 待进一步确认。"])
def test_b1_archive_and_unknown_status_icons_pass_check_5(
    tmp_path: Path, status_line: str
) -> None:
    root = tmp_path / "proj"
    docs_root = root / "project_docs"
    src_dir = root / "archive"
    _write(src_dir / "record.txt", "data\n")
    _write(docs_root / "index.md", "# proj\n")
    doc_path = docs_root / "archive.md"
    _write(
        doc_path,
        "\n".join(
            [
                "# archive",
                "",
                "**导航**: **archive**",
                "",
                "<!-- AUTO-GENERATED v3.0: folder-doc START -->",
                "",
                "## 概述",
                "",
                "`archive` 目录保存历史归档记录，当前包含 1 个直接文件 `record.txt`，无子目录。",
                "代表性文件包括 `record.txt`，承载归档数据快照。",
                "上级目录为 `index`，本目录为 1 个直接文件提供归属边界。",
                "定位上它由 `index` 直接承载，不自行调度其他子系统。",
                "输入来自上游测试与审计流程产出的快照记录。",
                "输出为可供人工复核与追溯查询的只读历史依据。",
                "边界上仅描述本层文件，不与同级目录共享可变状态。",
                "失败模式为归档文件缺失或时间戳漂移，此时以状态标记提示而非静默通过。",
                "",
                "## 系统角色",
                "",
                "`archive` 作为项目中的历史归档模块组件，负责接收上游测试与审计流程产出的快照输入，保存 `record.txt` 等记录并向下游人工复核与追溯查询提供只读依据。",
                "",
                "## 文件清单",
                "",
                "| 文件名 | 角色 | 关键内容 |",
                "|--------|------|----------|",
                "| `record.txt` | 归档数据 | 历史记录 |",
                "",
                "## 依赖关系",
                "",
                "| 方向 | 模块 | 关系 | 文档 |",
                "|------|------|------|------|",
                "| ⬆ 上游 | `index` | 承接项目顶层测试归档流程写入的记录 | [index.md](index.md) |",
                "",
                "## 数据与状态",
                "",
                "本目录仅持有 `record.txt` 这一持久化文本，无运行期内存状态。",
                "跨进程协调由上层 `project_docs` 契约管理路径约定，本目录不持有独立锁。",
                "",
                "## 性能与资源特征",
                "",
                "归档读取按文件线性扫描，复杂度与记录数成正比，当前量级为 O(1)。",
                "无并发 worker 常驻，单次读取内存占用与文件字数成正比。",
                "",
                "## 变更与迁移注意",
                "",
                "本文档遵循 doc_contract_version=4.2，`record.txt` 结构自首版保持不变。",
                "契约升级时通过 `--upgrade-plan` 报告差异，再以 `--migrate-manifest` 迁移。",
                "",
                "## 状态",
                "",
                status_line,
                "",
                "<!-- AUTO-GENERATED v3.0: folder-doc END -->",
                f"<!-- Last synced: {SYNCED} by proj-doc-builder v4.1 -->",
                "",
            ]
        ),
    )
    result = validate_doc.validate_doc(
        doc_path, src_dir, project_docs_dir=docs_root, project_root=root
    )
    check5 = next(c for c in result["checks"] if c["id"] == 5)
    assert check5["result"] == "PASS"
    assert result["qualified"] is True


# ---------------------------------------------------------------------------
# B2 & B5: --summary exposes skipped/boundary & --full exposes changes_note
# ---------------------------------------------------------------------------
def test_b2_b5_summary_includes_boundary_and_full_includes_changes_note(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _setup_mini_project(tmp_path)
    # Add a boundary directory with 2 subdirectories
    _write(root / "vendor_sdk" / "CLAUDE.md", "# Vendor SDK\n")
    _write(root / "vendor_sdk" / "sub1" / "a.c", "int a;\n")
    _write(root / "vendor_sdk" / "sub2" / "b.c", "int b;\n")

    exit_code = sync_project_docs.main(
        [str(root), "--dry-run", "--full", "--summary", "--json"]
    )
    assert exit_code in (sync_project_docs.EXIT_OK, sync_project_docs.EXIT_GATE_FAILED)
    payload = json.loads(capsys.readouterr().out)

    # B2: skipped/boundary info preserved in compact summary
    skipped = payload["summary"]["skipped"]
    assert skipped["boundary_directories"] == 1
    assert skipped["boundary_subdirectories"] == 2
    assert "skipped_directory_count" in skipped

    # B5: changes_note explains --full semantics
    assert "changes_note" in payload
    assert "--full" in payload["changes_note"]


# ---------------------------------------------------------------------------
# B3: --suggest-excludes works on existing project with .projdoc.toml
# ---------------------------------------------------------------------------
def test_b3_suggest_excludes_on_existing_project(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _write(root / "reports" / "r1.json", "{}\n")
    _write(root / "output" / "o1.json", "{}\n")
    _write(root / ".projdoc.toml", '[scan]\nexclude_paths = ["reports"]\n')

    res, code = sync_project_docs.suggest_excludes_project(root)
    assert code == sync_project_docs.EXIT_OK
    assert res["mode"] == "suggest-excludes"
    assert res["config_exists"] is True
    suggested_paths = [item["path"] for item in res["suggested_excludes"]]
    assert "output" in suggested_paths
    assert "reports" not in suggested_paths
    assert res["already_excluded_count"] == 1


# ---------------------------------------------------------------------------
# B4: sentence count handles e.g. / v3.20. / identifiers accurately
# ---------------------------------------------------------------------------
def test_b4_sentence_count_identifier_and_abbreviation_accuracy() -> None:
    text = "见 FIPS 197, e.g. AES-128. 调用 pycryptodome v3.20. 结果与 NIST 一致。"
    assert validate_doc._sentence_count(text) == 3

    text2 = "参考 Fig. 2 与 Sec. 3.1 说明。支持 TLS v1.3 协议。输出 JSON 结果。"
    assert validate_doc._sentence_count(text2) == 3


# ---------------------------------------------------------------------------
# C1 & C2: gen_docs_from_scaffold + --scaffold-dump --paths + --regenerate
# ---------------------------------------------------------------------------
def test_c1_c2_batch_generator_paths_filter_and_regenerate(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)

    # C2: --scaffold-dump --paths filters to only 'src'
    dump_path = root / "filtered_scaffold.json"
    _, _ = sync_project_docs.synchronize_project(
        root,
        apply=False,
        force_full=True,
        scaffold_dump=dump_path,
        paths_filter=["src"],
    )
    dumped = json.loads(dump_path.read_text(encoding="utf-8"))
    assert len(dumped["scaffold"]) == 1
    assert dumped["scaffold"][0]["path"] == "src"

    # C1: generate all docs from full scaffold and verify 100% pass validate_doc
    _generate_all_docs(root)
    assert (root / "project_docs" / "src.md").is_file()
    assert (root / "project_docs" / "archive.md").is_file()
    # Archive directory should automatically get 📦 历史存档 (B1 + C1)
    assert "📦 历史存档" in (root / "project_docs" / "archive.md").read_text(encoding="utf-8")

    report, code = sync_project_docs.synchronize_project(root, apply=False, force_full=True)
    assert code == sync_project_docs.EXIT_OK
    assert report["validation"]["audit_failure_count"] == 0

    # C2: --regenerate repairs a corrupted single document
    (root / "project_docs" / "src.md").write_text("# broken\n", encoding="utf-8")
    regen_res, regen_code = sync_project_docs.regenerate_documents(root, ["project_docs/src.md"])
    assert regen_code == sync_project_docs.EXIT_OK
    assert regen_res["regenerated_count"] == 1
    assert regen_res["regenerated"][0]["qualified"] is True


# ---------------------------------------------------------------------------
# D1: absolute path in document body emits advisory (not URL false positive)
# ---------------------------------------------------------------------------
def test_d1_absolute_path_advisory_ignores_urls(tmp_path: Path) -> None:
    root = _setup_mini_project(tmp_path)
    _generate_all_docs(root)
    src_doc = root / "project_docs" / "src.md"
    base_text = src_doc.read_text(encoding="utf-8")

    # URL with scheme should NOT trigger advisory
    src_doc.write_text(
        base_text.replace("## 状态", "参考链接: https://example.com/C:/path\n\n## 状态"),
        encoding="utf-8",
    )
    res_url = validate_doc.validate_doc(
        src_doc,
        root / "src",
        project_docs_dir=root / "project_docs",
        project_root=root,
    )
    assert res_url["advisories"] == []

    # Windows absolute path MUST trigger advisory without blocking qualified
    src_doc.write_text(
        base_text.replace("## 状态", "日志路径: `C:\\Users\\wuxia\\work\\log.txt`\n\n## 状态"),
        encoding="utf-8",
    )
    res_abs = validate_doc.validate_doc(
        src_doc,
        root / "src",
        project_docs_dir=root / "project_docs",
        project_root=root,
    )
    assert len(res_abs["advisories"]) == 1
    assert res_abs["advisories"][0]["code"] == "absolute-path-in-body"
    assert res_abs["qualified"] is True
