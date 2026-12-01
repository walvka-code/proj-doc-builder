# -*- coding: utf-8 -*-
"""Focused tests for ``tools/validate/validate_doc.py``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import validate_doc as validator

STANDARD_OVERVIEW = (
    "本目录属于测试子系统中的算法模块，定位为接收协议向量并产出验证结论的执行单元。"
    "它从上游协议层 `proto` 接收结构化测试向量与配置参数。"
    "核心处理由 `PublicApi` 与 `run_case` 协作完成确定性计算。"
    "处理结果以 `Result` 结构交付给下游验证组件 `verifier`。"
    "本目录不负责测试调度与报告生成，仅承担单用例的执行。"
    "失败路径通过 `DEFAULT_MODE` 切换降级，并在异常时回滚中间产物。"
    "与同级 `adapter` 目录共享测试上下文总线但无写竞争。"
    "文件清单含 `__init__.py` 与 `core.py` 两个直接文件。"
)
STANDARD_ROLE = (
    "本目录位于测试子系统的数据层，作为算法模块接收上游协议栈传入的测试向量。"
    "它依赖核心接口完成处理，并把输出结果传递给下游验证组件，同时与同级适配器"
    "协作保持数据格式一致。"
)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _standard_document(*, overview: str = STANDARD_OVERVIEW) -> str:
    return f"""# module — 标准测试模块

**导航**: src > **module**

## 概述

{overview}

## 文件清单

| 文件 | 用途 | 关键内容 |
|------|------|---------|
| `__init__.py` | 包入口 | 导出公共接口 |
| `core.py` | 核心实现 | 定义执行流程 |

## 关键符号

| 符号 | 类型 | 定义位置 | 说明 |
|------|------|---------|------|
| `PublicApi` | class | `core.py:L10` | 公共接口 |
| `run_case` | function | `core.py:L20` | 执行用例 |
| `DEFAULT_MODE` | constant | `core.py:L5` | 默认模式 |

## 子目录

| 子目录 | 用途 | 文档 |
|--------|------|------|
| `child/` | 子模块实现 | [child.md](module/child.md) |

## 依赖关系

| 方向 | 模块 | 关系 | 文档 |
|------|------|------|------|
| ⬆ 上游 | parent | 依赖父模块提供的核心接口定义 | [parent.md](parent.md) |

## 系统角色

{STANDARD_ROLE}

## 数据与状态

本目录读取 `core.py` 中的 `DEFAULT_MODE` 常量作为运行期开关，不写入持久化文件。
跨进程状态由上层 `project_docs` 契约管理，本目录不持有独立锁或 journal。

## 性能与资源特征

符号提取对 `core.py` 做单次 AST 解析，复杂度与文件数线性相关，当前量级为 O(2)。
无并发 worker 常驻，单次校验内存占用与文档字数成正比。

## 变更与迁移注意

本文档遵循 doc_contract_version=4.2，接口 `PublicApi.run_case` 自 v4.1 起保持签名不变。
契约升级时通过 `--upgrade-plan` 报告差异，再以 `--migrate-manifest` 迁移。

## 状态

✅ 完整 — 标准模块已经实现。
"""


def _make_standard_tree(
    tmp_path: Path,
    *,
    overview: str = STANDARD_OVERVIEW,
) -> tuple[Path, Path, Path, Path]:
    project_root = tmp_path / "project"
    docs_root = project_root / "project_docs"
    source_dir = project_root / "src" / "module"
    source_dir.mkdir(parents=True)
    (source_dir / "child").mkdir()
    _write(source_dir / "__init__.py", "# -*- coding: utf-8 -*-\n")
    _write(
        source_dir / "core.py",
        "# -*- coding: utf-8 -*-\n"
        "DEFAULT_MODE = 'test'\n\n"
        "class PublicApi:\n"
        "    pass\n\n"
        "def run_case():\n"
        "    pass\n",
    )
    _write(docs_root / "src" / "parent.md", "# parent\n")
    _write(docs_root / "src" / "module" / "child.md", "# child\n")
    doc_path = docs_root / "src" / "module.md"
    _write(doc_path, _standard_document(overview=overview))
    return project_root, docs_root, source_dir, doc_path


def _validate_standard(
    project_root: Path,
    docs_root: Path,
    source_dir: Path,
    doc_path: Path,
    **kwargs: object,
) -> dict:
    return validator.validate_doc(
        doc_path,
        source_dir,
        project_docs_dir=docs_root,
        project_root=project_root,
        **kwargs,
    )


def _check(result: dict, check_id: int) -> dict:
    return next(item for item in result["checks"] if item["id"] == check_id)


def test_standard_profile_passes_exact_inventory_links_and_content(
    tmp_path: Path,
) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(tmp_path)

    result = _validate_standard(project_root, docs_root, source_dir, doc_path)

    assert result["profile"] == validator.PROFILE_STANDARD
    assert result["qualified"] is True
    assert result["ok"] is True
    assert result["failed"] == 0
    assert result["critical_failed"] == 0
    assert len(result["checks"]) == 12
    assert _check(result, 1)["result"] == "PASS"
    assert _check(result, 4)["result"] == "PASS"
    assert _check(result, 9)["result"] == "PASS"


@pytest.mark.parametrize(
    "overview, sentence_count",
    [
        ("本目录属于测试模块。它向下游输出结果。", 2),
        (
            "本目录属于测试模块。它接收输入。它执行处理。它输出结果。它记录状态。"
            "它读取配置。它校验参数。",
            7,
        ),
    ],
)
def test_standard_overview_requires_at_least_eight_sentences(
    tmp_path: Path,
    overview: str,
    sentence_count: int,
) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(
        tmp_path,
        overview=overview,
    )

    result = _validate_standard(project_root, docs_root, source_dir, doc_path)

    overview_check = _check(result, 2)
    assert overview_check["result"] == "FAIL"
    assert f"{sentence_count} 句话" in overview_check["detail"]
    assert overview_check["severity"] == "advisory"
    assert result["critical_failed"] == 0


def test_standard_role_and_dependency_must_be_substantive(tmp_path: Path) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(tmp_path)
    content = doc_path.read_text(encoding="utf-8")
    content = content.replace(
        STANDARD_ROLE,
        "这里记录了一段长度足够但没有架构位置和协作含义的普通说明文字，"
        "只是反复描述当前目录已经存在并包含若干内容，不说明实际数据关系。",
    ).replace(
        "依赖父模块提供的核心接口定义",
        "待补充",
    )
    _write(doc_path, content)

    result = _validate_standard(project_root, docs_root, source_dir, doc_path)

    role_check = _check(result, 3)
    dependency_check = _check(result, 9)
    assert role_check["result"] == "FAIL"
    assert "所属子系统、协议层或模块" in role_check["detail"]
    assert dependency_check["result"] == "FAIL"
    assert "关系说明不够具体" in dependency_check["detail"]


def test_placeholder_profile_does_not_require_three_symbols_or_long_role(
    tmp_path: Path,
) -> None:
    project_root = tmp_path / "project"
    docs_root = project_root / "project_docs"
    source_dir = project_root / "src" / "empty"
    source_dir.mkdir(parents=True)
    _write(source_dir / "__init__.py", "# -*- coding: utf-8 -*-\n")
    _write(docs_root / "src.md", "# src\n")
    doc_path = docs_root / "src" / "empty.md"
    _write(
        doc_path,
        """# empty — 占位包

**导航**: src > **empty**

## 概述

本目录当前为占位。待后续实现。

## 文件清单

| 文件 | 用途 |
|------|------|
| `__init__.py` | 包初始化文件 |

## 系统角色

> 参见 [父目录文档](../src.md)。

## 状态

⬜ 占位 — 目录已建立，待实现。
""",
    )

    result = validator.validate_doc(
        doc_path,
        source_dir,
        project_docs_dir=docs_root,
        project_root=project_root,
    )

    assert result["profile"] == validator.PROFILE_PLACEHOLDER
    assert result["qualified"] is True
    assert _check(result, 2)["result"] == "PASS"
    assert _check(result, 3)["result"] == "PASS"
    assert _check(result, 6)["result"] == "N/A"
    assert _check(result, 9)["result"] == "N/A"


def test_file_manifest_reports_missing_extra_and_duplicate_rows(tmp_path: Path) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(tmp_path)
    content = doc_path.read_text(encoding="utf-8")
    content = content.replace(
        "| `core.py` | 核心实现 | 定义执行流程 |",
        "| `ghost.py` | 错误条目 | 不存在 |\n" "| `ghost.py` | 重复错误条目 | 不存在 |",
    )
    _write(doc_path, content)

    result = _validate_standard(project_root, docs_root, source_dir, doc_path)

    file_check = _check(result, 1)
    assert file_check["result"] == "FAIL"
    assert "遗漏文件: core.py" in file_check["detail"]
    assert "多余文件: ghost.py" in file_check["detail"]
    assert "重复文件: ghost.py" in file_check["detail"]
    assert result["critical_failed"] >= 1


def test_subdirectory_manifest_requires_exact_existing_markdown_target(
    tmp_path: Path,
) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(tmp_path)
    content = doc_path.read_text(encoding="utf-8").replace(
        "[child.md](module/child.md)",
        "[wrong.md](parent.md)",
    )
    _write(doc_path, content)

    result = _validate_standard(project_root, docs_root, source_dir, doc_path)

    subdir_check = _check(result, 4)
    assert subdir_check["result"] == "FAIL"
    assert "链接目标错误" in subdir_check["detail"]
    assert "src/module/child.md" in subdir_check["detail"]


def test_unsafe_markdown_link_is_a_critical_error(tmp_path: Path) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(tmp_path)
    content = doc_path.read_text(encoding="utf-8").replace(
        STANDARD_ROLE,
        STANDARD_ROLE + " [越界链接](../../../outside.md)",
    )
    _write(doc_path, content)

    result = _validate_standard(project_root, docs_root, source_dir, doc_path)

    assert result["qualified"] is False
    assert result["critical"] is True
    assert result["critical_failed"] >= 1
    assert result["error_code"] == "unsafe-markdown-link"
    assert "target-outside-docs-root" in result["error"]


def test_document_and_source_paths_cannot_escape_trusted_roots(tmp_path: Path) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(tmp_path)
    outside_doc = tmp_path / "outside.md"
    _write(outside_doc, _standard_document())
    outside_source = tmp_path / "outside-source"
    outside_source.mkdir()

    escaped_doc = validator.validate_doc(
        outside_doc,
        source_dir,
        project_docs_dir=docs_root,
        project_root=project_root,
    )
    escaped_source = validator.validate_doc(
        doc_path,
        outside_source,
        project_docs_dir=docs_root,
        project_root=project_root,
    )
    unbounded_doc = validator.validate_doc(outside_doc, source_dir)

    assert escaped_doc["error_code"] == "path-or-input-error"
    assert "越界" in escaped_doc["error"]
    assert escaped_source["error_code"] == "path-or-input-error"
    assert "越过项目根目录" in escaped_source["error"]
    assert unbounded_doc["error_code"] == "path-or-input-error"
    assert "project_docs" in unbounded_doc["error"]
    assert escaped_doc["critical_failed"] == 1
    assert escaped_source["critical_failed"] == 1
    assert unbounded_doc["critical_failed"] == 1


def test_validate_index_doc_against_root(tmp_path: Path) -> None:
    project_root = tmp_path / "project"
    docs_root = project_root / "project_docs"
    docs_root.mkdir(parents=True)
    (project_root / "main.py").write_text("def main():\n    pass\n", encoding="utf-8")
    (project_root / "src").mkdir()
    (docs_root / "src.md").write_text("# src\n", encoding="utf-8")

    index_content = """# index — 项目全息总览

**导航**: **项目全息总览**

## 概述

系统提供统一端到端量化分析与自动交易能力，定位为顶层总控与架构拓扑中枢。
微内核分层架构解耦数据采集、因子计算与执行撮合，由 `main` 入口统一调度。
上游从数据中台接收行情快照与配置参数，经事件总线分发到研判与执行子系统。
核心处理由 `微内核` 与 `动态研判` 协作完成策略生成与风控校验。
交付产物为交易指令与研报，向 `交易执行` 子系统输出。
本目录不承担单用例测试与日志归档，仅做顶层编排。
失败路径通过事件总线回滚未完成事务并降级为只读研报模式。
顶层直接文件 `main.py` 与子目录 `src/` 共同构成运行入口。

## 文件清单

| 文件 | 用途 | 关键内容 |
|---|---|---|
| `main.py` | 统一主入口 | `main` |

## 子目录

| 子目录 | 用途 | 文档 |
|---|---|---|
| `src/` | 核心源码 | [src.md](src.md) |

## 关键符号

| 符号 | 类型 | 定义位置 | 说明 |
|---|---|---|---|
| `main` | function | `main.py:L1` | 启动入口 |

## 依赖关系

| 方向 | 模块 | 关系 | 文档 |
|---|---|---|---|
| ⬇ 下游 | `src` | 驱动核心计算流水线 | [src.md](src.md) |

## 系统角色

本模块作为系统的顶层总控与架构拓扑中枢，统一调用底层微内核、数据中台、动态研判与交易执行交付子系统，为下游提供统一服务接口。

## 数据与状态

顶层目录不直接持有持久化数据，运行期状态由事件总线在内存中流转。
跨进程协调通过 `project_docs` 契约定义的路径约定，无独立锁。

## 性能与资源特征

单次启动按子目录线性分发任务，开销与子目录数成正比（当前量级 O(2)）。
无并发 worker 常驻，顶层编排延迟主要来自下游子系统的处理时长。

## 变更与迁移注意

本文档遵循 doc_contract_version=4.2，`main` 入口签名自首版保持不变。
契约升级时通过 `--upgrade-plan` 报告差异，再以 `--migrate-manifest` 迁移。

## 状态

✅ 完整
"""
    index_doc = docs_root / "index.md"
    _write(index_doc, index_content)

    result = validator.validate_doc(
        index_doc,
        project_root,
        project_docs_dir=docs_root,
        project_root=project_root,
    )
    assert result["qualified"] is True
    assert result["failed"] == 0
    assert result["critical_failed"] == 0



def test_symbol_table_rejects_hallucinated_symbol(tmp_path: Path) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(tmp_path)
    content = doc_path.read_text(encoding="utf-8").replace(
        "| `PublicApi` | class | `core.py:L10` | 公共接口 |",
        "| `HallucinatedClass` | class | `core.py:L10` | 虚构的类 |",
    )
    _write(doc_path, content)

    result = _validate_standard(project_root, docs_root, source_dir, doc_path)
    symbol_check = _check(result, 6)
    assert symbol_check["result"] == "FAIL"
    assert "未在 core.py 的 AST 定义中找到" in symbol_check["detail"]


def test_banned_boilerplate_phrases(tmp_path: Path) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(tmp_path)
    content = doc_path.read_text(encoding="utf-8").replace(
        "定义执行流程",
        "核心业务逻辑与基础设施功能",
    )
    _write(doc_path, content)

    result = _validate_standard(project_root, docs_root, source_dir, doc_path)
    banned_check = _check(result, 7)
    assert banned_check["result"] == "FAIL"
    assert "核心业务逻辑与基础设施功能" in banned_check["detail"]



def test_missing_and_invalid_utf8_documents_return_complete_stable_results(
    tmp_path: Path,
) -> None:
    project_root = tmp_path / "project"
    docs_root = project_root / "project_docs"
    docs_root.mkdir(parents=True)
    source_dir = project_root / "src" / "module"
    source_dir.mkdir(parents=True)
    missing = docs_root / "src" / "missing.md"
    bad_utf8 = docs_root / "src" / "bad.md"
    bad_utf8.parent.mkdir(parents=True)
    bad_utf8.write_bytes(b"# title\n\xff")

    missing_result = validator.validate_doc(
        missing,
        source_dir,
        project_docs_dir=docs_root,
        project_root=project_root,
    )
    bad_result = validator.validate_doc(
        bad_utf8,
        source_dir,
        project_docs_dir=docs_root,
        project_root=project_root,
    )

    expected_keys = {
        "schema_version",
        "file",
        "source_dir",
        "requested_profile",
        "profile",
        "checks",
        "passed",
        "failed",
        "na",
        "known_issue_count",
        "known_issues",
        "advisories",
        "critical_failed",
        "critical",
        "qualified",
        "ok",
        "error_code",
        "error",
        "errors",
    }
    assert set(missing_result) == expected_keys
    assert set(bad_result) == expected_keys
    assert len(missing_result["checks"]) == 12
    assert len(bad_result["checks"]) == 12
    assert missing_result["na"] == 12
    assert bad_result["na"] == 12
    assert missing_result["error_code"] == "document-not-found"
    assert bad_result["error_code"] == "invalid-utf8"
    assert missing_result["qualified"] is False
    assert bad_result["qualified"] is False


def test_cli_json_is_pure_and_missing_file_exits_critical(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project_root = tmp_path / "project"
    docs_root = project_root / "project_docs"
    docs_root.mkdir(parents=True)
    source_dir = project_root / "src" / "module"
    source_dir.mkdir(parents=True)
    missing = docs_root / "src" / "missing.md"

    exit_code = validator.main(
        [
            str(missing),
            "--source-dir",
            str(source_dir),
            "--project-docs",
            str(docs_root),
            "--project-root",
            str(project_root),
            "--json",
        ]
    )
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == validator.EXIT_CRITICAL_ERROR
    assert payload["error_code"] == "document-not-found"
    assert payload["qualified"] is False
    assert captured.err == ""
    assert captured.out.lstrip().startswith("{")
    assert captured.out.rstrip().endswith("}")


def test_cli_exit_policy_distinguishes_advisory_strict_and_critical(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    project_root, docs_root, source_dir, doc_path = _make_standard_tree(
        tmp_path,
        overview="本目录属于测试模块。它向下游输出结果。",
    )
    args = [
        str(doc_path),
        "--source_dir",
        str(source_dir),
        "--project-docs",
        str(docs_root),
        "--project-root",
        str(project_root),
        "--json",
    ]

    advisory_exit = validator.main(args)
    advisory_output = capsys.readouterr()
    strict_exit = validator.main([*args, "--strict"])
    strict_output = capsys.readouterr()

    assert advisory_exit == validator.EXIT_OK
    assert strict_exit == validator.EXIT_VALIDATION_FAILED
    assert json.loads(advisory_output.out)["failed"] == 1
    assert json.loads(strict_output.out)["failed"] == 1
    assert advisory_output.err == ""
    assert strict_output.err == ""

    content = doc_path.read_text(encoding="utf-8").replace(
        "| `core.py` | 核心实现 | 定义执行流程 |",
        "| `ghost.py` | 错误条目 | 不存在 |",
    )
    _write(doc_path, content)
    critical_exit = validator.main(args)
    critical_output = capsys.readouterr()

    assert critical_exit == validator.EXIT_VALIDATION_FAILED
    assert json.loads(critical_output.out)["critical_failed"] >= 1
    assert critical_output.err == ""


def _rich_section_doc(section: str, body: str) -> str:
    """Minimal standard-profile document carrying one v4.5 rich section."""

    return (
        "# 模块文档\n\n## 概述\n\n"
        + STANDARD_OVERVIEW
        + "\n\n## 数据与状态\n\n"
        + (body if section == "数据与状态" else "状态落在 `_manifest.json`，无进程内缓存。\n进程退出后由磁盘文件恢复。")
        + "\n\n## 性能与资源特征\n\n"
        + (body if section == "性能与资源特征" else "按目录数线性扫描，复杂度 O(n)。\n单次运行内存占用与文档数成正比。")
        + "\n\n## 变更与迁移注意\n\n"
        + (body if section == "变更与迁移注意" else "契约版本变化时先跑 `--upgrade-plan` 查看差异。\n再用 `--migrate-manifest` 迁移旧清单。")
        + "\n"
    )


@pytest.mark.parametrize(
    ("check", "section"),
    [
        (validator.check_10_data_state, "数据与状态"),
        (validator.check_11_perf_resources, "性能与资源特征"),
        (validator.check_12_change_migration, "变更与迁移注意"),
    ],
)
def test_rich_sections_accept_declared_not_applicable_with_reason(check, section) -> None:
    content = _rich_section_doc(section, "本节不适用：该目录只做纯函数计算，不持有任何持久化数据。")

    ok, detail = check(content)

    assert ok is True, detail
    assert "不适用" in detail


@pytest.mark.parametrize(
    ("check", "section"),
    [
        (validator.check_10_data_state, "数据与状态"),
        (validator.check_11_perf_resources, "性能与资源特征"),
        (validator.check_12_change_migration, "变更与迁移注意"),
    ],
)
def test_rich_sections_reject_not_applicable_without_reason(check, section) -> None:
    content = _rich_section_doc(section, "本节不适用：")

    ok, detail = check(content)

    assert ok is False
    assert "未给出具体理由" in detail


def test_rich_section_reason_strips_whitespace_not_letters() -> None:
    """Regression: the not-applicable reason stripper must trim whitespace and
    punctuation, never the ASCII letters n/t (a prior build used ``\\n\\t``
    in the source, which Python evaluated to backslash+n and stripped letters)."""

    reason = "nnnnnn"
    assert len(reason) == 6
    content = _rich_section_doc("数据与状态", f"本节不适用：{reason}")

    ok, detail = validator.check_10_data_state(content)

    assert ok is True, detail
    assert "不适用" in detail


def test_rich_section_reason_trims_trailing_newline() -> None:
    """A reason followed by stray whitespace must still be measured by its text."""

    content = _rich_section_doc(
        "数据与状态",
        "本节不适用：该模块不落盘任何运行期状态\n\n",
    )

    ok, detail = validator.check_10_data_state(content)

    assert ok is True, detail


@pytest.mark.parametrize(
    ("check", "section"),
    [
        (validator.check_10_data_state, "数据与状态"),
        (validator.check_11_perf_resources, "性能与资源特征"),
        (validator.check_12_change_migration, "变更与迁移注意"),
    ],
)
def test_rich_sections_reject_short_body(check, section) -> None:
    content = _rich_section_doc(section, "只有一句话。")

    ok, detail = check(content)

    assert ok is False
    assert "过短" in detail or "2 句" in detail


def test_rich_sections_are_skipped_for_placeholder_profile() -> None:
    context = validator._ValidationContext(
        doc_path=Path("placeholder.md"),
        docs_root=Path("project_docs"),
        doc_relative="placeholder.md",
        project_root=Path("."),
        source_dir=None,
        source_files=None,
        source_subdirs=None,
        profile=validator.PROFILE_PLACEHOLDER,
    )

    ok, detail = validator.check_10_data_state("# 占位\n", context=context)

    assert ok is True
    assert "placeholder" in detail
