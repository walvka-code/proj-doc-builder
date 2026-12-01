# -*- coding: utf-8 -*-
"""Reference batch document generator consuming sync_project_docs --scaffold-dump JSON.

Completes the 4-step zero-to-docs workflow:
    1. sync_project_docs.py --init
    2. sync_project_docs.py --dry-run --scaffold-dump scaffold.json
    3. gen_docs_from_scaffold.py --scaffold scaffold.json --project-root .
    4. sync_project_docs.py --apply
"""

from __future__ import annotations
import sys as _bootstrap_sys
from pathlib import Path as _bootstrap_path
_bootstrap_sys.dont_write_bytecode = True
_bootstrap_sys.path.insert(0, str(_bootstrap_path(__file__).resolve().parents[1]))
import _paths  # noqa: E402
_paths.install()

import argparse
import ast
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import project_docs_contract as contract

GENERATOR_VERSION = "4.5"
_ARCHIVE_SEGMENTS = frozenset({"archive", "archives", "legacy", "deprecated", "old", "backup", "backups"})

_ROLE_BY_SUFFIX: dict[str, str] = {
    ".py": "Python 源码",
    ".pyi": "Python 类型存根",
    ".c": "C 源码",
    ".h": "C/C++ 头文件",
    ".cpp": "C++ 源码",
    ".hpp": "C++ 头文件",
    ".rs": "Rust 源码",
    ".js": "JavaScript 脚本",
    ".mjs": "ES 模块脚本",
    ".ts": "TypeScript 源码",
    ".json": "JSON 配置/数据",
    ".toml": "TOML 配置",
    ".yaml": "YAML 配置",
    ".yml": "YAML 配置",
    ".md": "Markdown 说明",
    ".sh": "Shell 脚本",
    ".ps1": "PowerShell 脚本",
    ".bat": "批处理脚本",
    ".cmake": "CMake 构建脚本",
    ".txt": "文本说明",
    ".csv": "CSV 数据表",
    ".sql": "SQL 脚本",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _file_role(filename: str) -> str:
    lower = filename.casefold()
    if lower == "__init__.py":
        return "包入口"
    if lower == "readme.md":
        return "目录说明"
    if lower in {"cmakelists.txt", "makefile"}:
        return "构建配置"
    if lower.startswith("test_") and lower.endswith(".py"):
        return "单元测试"
    suffix = Path(filename).suffix.casefold()
    return _ROLE_BY_SUFFIX.get(suffix, "项目文件")


def _is_archive_path(rel_path: str) -> bool:
    parts = [p.casefold() for p in PurePosixPath(rel_path).parts if p]
    return any(p in _ARCHIVE_SEGMENTS for p in parts)


def _extract_py_file_summary(file_path: Path) -> tuple[str, list[tuple[str, str, str]]]:
    """Return (one-line summary, [(symbol, kind, filename)]) for a Python file."""
    symbols: list[tuple[str, str, str]] = []
    if not file_path.is_file():
        return "源码文件", symbols
    try:
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        tree = ast.parse(text, filename=file_path.name)
    except (OSError, SyntaxError, ValueError):
        return "Python 源码文件", symbols

    doc = ast.get_docstring(tree)
    first_line = doc.strip().splitlines()[0].strip() if doc and doc.strip() else ""

    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            symbols.append((node.name, "类", file_path.name))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            symbols.append((node.name, "函数", file_path.name))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    symbols.append((target.id, "常量/变量", file_path.name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if not node.target.id.startswith("_"):
                symbols.append((node.target.id, "常量/变量", file_path.name))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                exported = alias.asname or alias.name
                if exported != "*" and not exported.startswith("_"):
                    symbols.append((exported, "导出符号", file_path.name))

    if first_line:
        summary = first_line[:60].replace("|", "/")
    elif symbols:
        names = ", ".join(f"`{s[0]}`" for s in symbols[:3])
        summary = f"定义或导出 {names}"
    else:
        summary = f"位于目录中的 `{file_path.name}` 实现"
    return summary, symbols


def _describe_file(source_dir: Path, filename: str) -> tuple[str, list[tuple[str, str, str]]]:
    file_path = source_dir / filename
    if filename.casefold().endswith(".py"):
        return _extract_py_file_summary(file_path)
    if filename.casefold().endswith(".md") and file_path.is_file():
        try:
            for line in file_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if stripped.startswith("#"):
                    heading = stripped.lstrip("#").strip()[:60].replace("|", "/")
                    if heading:
                        return f"文档标题：{heading}", []
        except OSError:
            pass
    if file_path.is_file():
        keys = _config_keys_summary(file_path)
        if keys:
            return "顶层键：" + "、".join(f"`{key}`" for key in keys), []
        if filename.casefold().endswith(".txt"):
            head = _read_text_head(file_path, 200)
            first = next((ln.strip() for ln in head.splitlines() if ln.strip()), "")
            if first:
                return f"文本首行：{first[:60].replace('|', '/')}", []
    return "非文本或未解析数据文件，未自动分析结构", []


def _read_text_head(file_path: Path, limit: int = 65536) -> str:
    try:
        return file_path.read_text(encoding="utf-8", errors="ignore")[:limit]
    except OSError:
        return ""


def _config_keys_summary(file_path: Path) -> list[str]:
    """Return up to five top-level keys/columns for config-like text files."""
    text = _read_text_head(file_path)
    if not text.strip():
        return []
    suffix = file_path.suffix.casefold()
    if suffix == ".json":
        try:
            payload = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            return []
        if isinstance(payload, Mapping):
            return [str(key) for key in list(payload)[:5]]
        return []
    if suffix in {".yaml", ".yml", ".toml", ".ini", ".cfg"}:
        keys = re.findall(r"^([A-Za-z_][\w.\-]*)\s*[:=]", text, flags=re.MULTILINE)
        return list(dict.fromkeys(keys))[:5]
    if suffix == ".csv":
        lines = text.splitlines()
        if lines:
            return [cell.strip() for cell in lines[0].split(",")[:5] if cell.strip()]
    return []


def _extension_mix(inv_files: Sequence[str]) -> str:
    """Return a compact suffix histogram such as ``12 个 .py、3 个 .md``."""

    counts: dict[str, int] = {}
    for name in inv_files:
        suffix = PurePosixPath(name).suffix.casefold() or "无扩展名"
        counts[suffix] = counts.get(suffix, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return "、".join(f"{count} 个 {suffix}" for suffix, count in ordered)


def _directory_role(
    inv_files: Sequence[str],
    inv_subdirs: Sequence[str],
    *,
    is_boundary: bool,
    is_archive: bool,
    profile: str,
    is_root: bool = False,
) -> str:
    """Derive a one-line role used in ``# <name> — <role>`` and the overview."""

    if is_root:
        # 仓库根的角色是「整个仓库的入口」，不能被根目录里偶然存在的脚本带偏
        return f"仓库根（{len(inv_files)} 个直接文件、{len(inv_subdirs)} 个顶层子目录）"
    if is_archive:
        return "历史归档目录"
    if profile == "placeholder":
        return "占位目录（待补充实现）"
    if is_boundary:
        return "边界子工程（含独立 CLAUDE.md）"
    lowered = [name.casefold() for name in inv_files]
    if "__init__.py" in lowered:
        py_count = sum(1 for name in lowered if name.endswith(".py"))
        return f"Python 包（{py_count} 个模块文件）"
    py_files = [name for name in lowered if name.endswith(".py")]
    if py_files and len(py_files) * 2 >= max(1, len(lowered)):
        test_files = [name for name in py_files if name.startswith("test_")]
        if len(test_files) * 2 >= len(py_files):
            return f"测试用例目录（{len(py_files)} 个测试脚本）"
        return f"Python 脚本目录（{len(py_files)} 个脚本）"
    counts: dict[str, int] = {}
    for name in lowered:
        suffix = PurePosixPath(name).suffix
        counts[suffix] = counts.get(suffix, 0) + 1
    if counts:
        suffix, count = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
        total = sum(counts.values())
        if suffix and count * 2 >= total:
            if suffix == ".md":
                return f"文档目录（{count} 篇 Markdown）"
            if suffix in {".c", ".h"}:
                return f"C 源码目录（{count} 个 C/头文件）"
            if suffix in {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".csv"}:
                return f"配置与数据目录（{count} 个配置文件）"
    if inv_subdirs:
        return f"分组目录（{len(inv_subdirs)} 个子目录）"
    return "项目目录"


def _normalize_filter_key(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/").strip("/")
    if cleaned.startswith("project_docs/"):
        cleaned = cleaned[len("project_docs/"):]
    if cleaned.endswith(".md"):
        cleaned = cleaned[:-3]
    if cleaned in {"", ".", "index"}:
        return ""
    return cleaned.casefold()


def generate_document_from_scaffold(
    item: Mapping[str, Any],
    project_root: Path,
    *,
    timestamp: str | None = None,
    valid_doc_paths: set[str] | None = None,
    title_prefix: str = "",
) -> str:
    """Render one Markdown document from a scaffold entry conforming to validate_doc."""

    rel_path = str(item.get("path", "") or "")
    display_name = rel_path or project_root.name or "项目根目录"
    short_name = PurePosixPath(rel_path).name if rel_path else project_root.name
    title_name = f"{title_prefix}{short_name}" if title_prefix else short_name
    profile = str(item.get("recommended_profile", "standard"))
    is_boundary = bool(item.get("is_boundary", False))
    inv_files = list(item.get("inventory_files") or [])
    inv_subdirs = list(item.get("inventory_subdirs") or [])
    links = item.get("precomputed_links") if isinstance(item.get("precomputed_links"), Mapping) else {}
    synced_at = timestamp or _utc_now()
    source_dir = project_root.joinpath(*PurePosixPath(rel_path).parts) if rel_path else project_root
    is_archive = _is_archive_path(rel_path)

    breadcrumb = (
        " > ".join([*PurePosixPath(rel_path).parts[:-1], f"**{short_name}**"])
        if rel_path
        else f"**{short_name}**"
    )

    if profile == "placeholder":
        # Placeholder directories must use ⬜ status (check_5 enforces this
        # for placeholder profile, regardless of archive flag).
        status_line = "⬜ 占位 — 目录已建立，当前无直接业务文件，待后续实现。"
        role = "占位目录（待补充实现）"
        placeholder_file_rows = [
            f"| `{fname}` | {_file_role(fname)} |"
            for fname in inv_files
        ]
        lines = [
            f"# {title_name} — {role}",
            "",
            f"**导航**: {breadcrumb}",
            "",
            "<!-- AUTO-GENERATED v3.0: folder-doc START -->",
            "",
            "## 概述",
            "",
            f"`{display_name}` 当前为占位目录，尚未包含直接源码文件或子目录。",
            "",
            "## 文件清单",
            "",
            "| 文件 | 用途 |",
            "|------|------|",
        ]
        lines.extend(placeholder_file_rows)
        lines.extend(
            [
                "",
                "## 系统角色",
                "",
                f"`{display_name}` 在当前项目结构中保留为占位模块节点，待后续补充实际源码或数据文件。",
                "",
                "## 状态",
                "",
                status_line,
                "",
                "<!-- AUTO-GENERATED v3.0: folder-doc END -->",
                f"<!-- Last synced: {synced_at} by proj-doc-builder v{GENERATOR_VERSION} -->",
                "",
            ]
        )
        return "\n".join(lines)

    # Standard profile
    file_rows: list[tuple[str, str, str]] = []
    all_symbols: list[tuple[str, str, str]] = []
    for fname in inv_files:
        desc, syms = _describe_file(source_dir, fname)
        file_rows.append((fname, _file_role(fname), desc))
        all_symbols.extend(syms)

    file_count = len(inv_files)
    subdir_count = len(inv_subdirs)
    role = _directory_role(
        inv_files,
        inv_subdirs,
        is_boundary=is_boundary,
        is_archive=is_archive,
        profile=profile,
        is_root=(not rel_path),
    )
    extension_mix = _extension_mix(inv_files)
    sample_names = ", ".join(f"`{name}`" for name in (inv_files[:3] or inv_subdirs[:3]))
    parent_path = PurePosixPath(rel_path).parent
    parent_name = parent_path.name if rel_path and str(parent_path) not in {"", "."} else ""
    parent_info = links.get("parent") if isinstance(links.get("parent"), Mapping) else None
    parent_rel = str(parent_info.get("relative_link", "")) if parent_info else ""
    parent_doc = str(parent_info.get("doc_path", "")) if parent_info else ""
    parent_link_ok = bool(parent_rel) and (valid_doc_paths is None or parent_doc in valid_doc_paths)
    parent_label = parent_name or project_root.name

    overview_sentences = [
        f"`{display_name}` 是项目源码树中的{role}，当前包含 {file_count} 个直接文件与 {subdir_count} 个直接子目录。",
        (
            f"直接文件以 {extension_mix} 为主，代表性文件包括 {sample_names}。"
            if sample_names and extension_mix
            else (
                f"直接子目录包括 {sample_names}。"
                if sample_names
                else "当前目录没有直接文件或子目录。"
            )
        ),
        (
            "目录内含独立的 `CLAUDE.md` 说明文件，本文档仅记录边界层摘要，不展开内部子目录。"
            if is_boundary
            else (
                f"上级目录为 `{parent_label}`，本目录为 {subdir_count} 个子目录与 "
                f"{file_count} 个直接文件提供归属边界。"
            )
        ),
        (
            f"定位上，它由 `{parent_label}` 按需引入，不自行调度其他子系统。"
            if not is_boundary
            else f"定位上，它由 `{parent_label}` 直接承载，不再向下展开内部实现。"
        ),
        (
            "输入来自上游模块的调用与配置参数，不主动轮询外部服务。"
            if not is_boundary
            else "输入来自上级流程一次性传入的路径与清单参数。"
        ),
        f"输出为可供 AI 直接读取的目录描述、文件清单与关键符号索引。",
        (
            "边界上不与同级目录共享可变状态，跨目录协作通过上级模块完成。"
            if not is_boundary
            else "边界上仅描述本层文件，子目录内部另有独立文档承载。"
        ),
        "失败模式为源文件缺失或指纹不同步，此时以状态标记提示漂移而非静默通过。",
    ]

    if not rel_path:
        # 仓库根：'项目源码树中的仓库根' 这种自指读起来没有信息，直接说它是入口
        overview_sentences[0] = (
            f"`{display_name}` 是项目总入口，仓库根下直接有 {file_count} 个文件"
            f"并组织 {subdir_count} 个顶层子目录。"
        )
        overview_sentences[2] = "上游无父模块，全部子系统都在本仓库内展开。"

    lines = [
        f"# {title_name} — {role}",
        "",
        f"**导航**: {breadcrumb}",
        "",
        "<!-- AUTO-GENERATED v3.0: folder-doc START -->",
        "",
        "## 概述",
        "",
        "".join(overview_sentences),
    ]
    if is_boundary:
        lines.extend(["", "> **边界目录**：本目录有独立的 CLAUDE.md，此处仅列概要。"])

    lines.extend(
        [
            "",
            "## 系统角色",
            "",
            (
                f"`{display_name}` 是 `{parent_label}` 下的一个目录模块（{role}），"
                f"向上游依赖父级目录的配置与调度输入，向下游为 {subdir_count} 个直接子目录提供归属边界，"
                f"并在本目录内组织 {file_count} 个直接文件的输入与输出。"
            ),
            "",
            "## 文件清单",
            "",
        ]
    )
    if file_rows:
        lines.extend(
            [
                "| 文件名 | 角色 | 关键内容 |",
                "|--------|------|----------|",
            ]
        )
        for fname, role, desc in file_rows:
            lines.append(f"| `{fname}` | {role} | {desc} |")
    else:
        lines.append("本目录无直接源码文件，职责由下级子目录承接。")

    if inv_subdirs and not is_boundary:
        children_meta = links.get("children") if isinstance(links.get("children"), list) else []
        child_by_name = {
            str(c.get("name")): c
            for c in children_meta
            if isinstance(c, Mapping) and isinstance(c.get("name"), str)
        }
        lines.extend(
            [
                "",
                "## 子目录",
                "",
                "| 目录 | 定位 | 文档 |",
                "|------|------|------|",
            ]
        )
        for subdir in inv_subdirs:
            meta = child_by_name.get(subdir)
            doc_cell = "待补充"
            if meta and meta.get("relative_link"):
                target_doc = str(meta.get("doc_path", ""))
                if valid_doc_paths is None or target_doc in valid_doc_paths:
                    doc_cell = f"[{subdir}.md]({meta['relative_link']})"
            lines.append(f"| `{subdir}/` | `{short_name}` 下属子目录 | {doc_cell} |")

    # Key symbols section when __init__.py exists and we extracted >= 3 unique symbols
    if "__init__.py" in inv_files:
        deduped: list[tuple[str, str, str]] = []
        seen_names: set[str] = set()
        for sym_name, sym_kind, sym_file in all_symbols:
            if sym_name not in seen_names:
                seen_names.add(sym_name)
                deduped.append((sym_name, sym_kind, sym_file))
        if len(deduped) >= 3:
            lines.extend(
                [
                    "",
                    "## 关键符号",
                    "",
                    "| 符号 | 类型 | 来源文件 | 说明 |",
                    "|------|------|----------|------|",
                ]
            )
            for sym_name, sym_kind, sym_file in deduped[:12]:
                lines.append(f"| `{sym_name}` | {sym_kind} | `{sym_file}` | `{short_name}` 公开{sym_kind} |")

    lines.extend(
        [
            "",
            "## 依赖关系",
            "",
            "| 方向 | 模块 | 关系 | 文档 |",
            "|------|------|------|------|",
        ]
    )
    dep_rows_added = 0
    if parent_link_ok:
        parent_name = PurePosixPath(parent_doc).name
        lines.append(
            f"| ⬆ 上游 | `{parent_name[:-3]}` | 承接上级目录的模块组织与配置输入 | [{parent_name}]({parent_rel}) |"
        )
        dep_rows_added += 1
    children_meta = links.get("children") if isinstance(links.get("children"), list) else []
    if not is_boundary:
        for child_meta in children_meta[:3]:
            if not isinstance(child_meta, Mapping):
                continue
            c_rel = str(child_meta.get("relative_link", ""))
            c_doc = str(child_meta.get("doc_path", ""))
            c_name = str(child_meta.get("name", ""))
            if c_rel and c_name and (valid_doc_paths is None or c_doc in valid_doc_paths):
                lines.append(
                    f"| ⬇ 下游 | `{c_name}` | 向下协调子目录 `{c_name}/` 实现与数据流转 | [{c_name}.md]({c_rel}) |"
                )
                dep_rows_added += 1
    if dep_rows_added == 0 and rel_path:
        depth = len(PurePosixPath(rel_path).parts) - 1
        index_rel = ("../" * depth) + "index.md"
        if valid_doc_paths is None or "project_docs/index.md" in valid_doc_paths:
            lines.append(
                f"| ⬆ 上游 | `index` | 承接项目顶层模块组织与配置输入 | [index.md]({index_rel}) |"
            )
            dep_rows_added += 1
    if dep_rows_added == 0:
        tests_meta = links.get("tests") if isinstance(links.get("tests"), Mapping) else None
        t_rel = str(tests_meta.get("relative_link", "")) if tests_meta else ""
        t_doc = str(tests_meta.get("doc_path", "")) if tests_meta else ""
        if t_rel and (valid_doc_paths is None or t_doc in valid_doc_paths):
            lines.append(
                f"| ↔ 协作 | `tests` | 与项目测试套件协同验证本目录行为 | [tests.md]({t_rel}) |"
            )
        else:
            lines.append(
                f"| ⬆ 上游 | `{short_name}` | 依赖项目根配置与运行环境输入 | 待补充 |"
            )

    # --- v4.5: 数据与状态 / 性能与资源特征 / 变更与迁移注意 三节 ---
    _state_ext = (".json", ".toml", ".yaml", ".yml", ".db", ".sqlite", ".state", ".lock")
    _state_files = [
        fname
        for fname in inv_files
        if fname.lower().endswith(_state_ext)
        or any(tok in fname.lower() for tok in ("state", "config", "manifest"))
    ]
    lines.extend(["", "## 数据与状态", ""])
    if _state_files:
        listed = "、".join(f"`{name}`" for name in _state_files[:5])
        lines.append(
            f"本目录直接持有以下配置/状态载体：{listed}。"
            "这些文件由本目录或上层工具在运行期读取或写入；"
            "跨进程协调通过 `project_docs` 契约定义的路径约定，"
            "未在本目录内引入独立进程锁或 journal。"
        )
    else:
        lines.append(
            "本节不适用：本目录为纯源码/文档目录，不直接读写持久化文件，"
            "也无跨进程共享状态或独立锁。"
        )

    lines.extend(["", "## 性能与资源特征", ""])
    if file_count or subdir_count:
        lines.append(
            f"本目录直接文件 {file_count} 个、直接子目录 {subdir_count} 个。"
            "文档同步按文件清单线性遍历，单目录开销与直接文件数成正比"
            f"（当前量级 O({max(file_count, 1)})）；"
            "符号提取对 Python 文件做单次 AST 解析，无跨目录递归常驻 worker。"
        )
    else:
        lines.append(
            "本节不适用：本目录无直接文件与子目录，不产生可测量的运行期开销。"
        )

    lines.extend(["", "## 变更与迁移注意", ""])
    lines.append(
        f"本文档遵循 doc_contract_version={contract.DOC_CONTRACT_VERSION}，"
        f"由 proj-doc-builder v{GENERATOR_VERSION} 按当前源码快照生成。"
        "契约升级时通过 `--upgrade-plan` 报告差异，再用 `--migrate-manifest` 迁移；"
        "本目录无独立的对外 API 契约变化记录，迁移仅同步文档结构与文件清单。"
    )

    if is_archive:
        status_text = "📦 历史存档 — 归档内容与历史记录快照，仅供追溯参考。"
    elif file_count > 0 or subdir_count > 0:
        status_text = "✅ 完整 — 目录结构与文件清单已按当前源码快照同步生成。"
    else:
        status_text = "🔶 开发中 — 目录结构已建立，内容持续补充中。"

    lines.extend(
        [
            "",
            "## 状态",
            "",
            status_text,
            "",
            "<!-- AUTO-GENERATED v3.0: folder-doc END -->",
            f"<!-- Last synced: {synced_at} by proj-doc-builder v{GENERATOR_VERSION} -->",
            "",
        ]
    )
    return "\n".join(lines)


def _compute_title_prefixes(scaffold: Sequence[Any]) -> dict[str, str]:
    """Return ``{rel_path: prefix}`` so identical ``name — role`` titles stay unique.

    A prefix is only assigned to directories whose bare title collides with another
    directory. The shortest trailing path segments that disambiguate the whole group
    are used, so titles stay readable instead of always carrying a full path.
    """

    entries: list[tuple[str, str, str, tuple[str, ...]]] = []
    for item in scaffold:
        if not isinstance(item, Mapping):
            continue
        rel_path = str(item.get("path", "") or "")
        if not rel_path:
            continue
        short_name = PurePosixPath(rel_path).name
        profile = str(item.get("recommended_profile", "standard"))
        inv_files = list(item.get("inventory_files") or [])
        inv_subdirs = list(item.get("inventory_subdirs") or [])
        role = _directory_role(
            inv_files,
            inv_subdirs,
            is_boundary=bool(item.get("is_boundary", False)),
            is_archive=_is_archive_path(rel_path),
            profile=profile,
            is_root=(not rel_path),
        )
        entries.append((rel_path, short_name, role, PurePosixPath(rel_path).parts[:-1]))

    groups: dict[tuple[str, str], list[tuple[str, tuple[str, ...]]]] = {}
    for rel_path, short_name, role, parents in entries:
        groups.setdefault((short_name, role), []).append((rel_path, parents))

    prefixes: dict[str, str] = {}
    for (short_name, _role), members in groups.items():
        if len(members) < 2:
            continue
        for depth in range(1, 7):
            candidate_prefixes = {
                rel_path: "/".join(parents[-depth:]) + "/" if depth <= len(parents) else ""
                for rel_path, parents in members
            }
            if len(set(candidate_prefixes.values())) == len(members):
                for rel_path, prefix in candidate_prefixes.items():
                    if prefix:
                        prefixes[rel_path] = prefix
                break
    return prefixes


def generate_from_scaffold_file(
    scaffold_path: Path,
    project_root: Path,
    *,
    paths_filter: Sequence[str] | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
    timestamp: str | None = None,
) -> dict[str, Any]:
    raw = scaffold_path.read_text(encoding="utf-8")
    payload = json.loads(raw)
    scaffold = payload.get("scaffold") if isinstance(payload, Mapping) else None
    if not isinstance(scaffold, list):
        raise ValueError(f"scaffold file does not contain a 'scaffold' list: {scaffold_path}")

    allowed_keys = {_normalize_filter_key(p) for p in paths_filter} if paths_filter else None
    valid_doc_paths: set[str] = {
        str(item["doc_path"])
        for item in scaffold
        if isinstance(item, Mapping) and isinstance(item.get("doc_path"), str)
    }
    docs_root = project_root / "project_docs"
    if docs_root.is_dir():
        for existing in contract.discover_active_markdown_paths(docs_root):
            valid_doc_paths.add(f"project_docs/{existing}")

    written: list[str] = []
    skipped_existing: list[str] = []
    ts = timestamp or _utc_now()

    # Pre-compute H1 disambiguation prefixes for same-name directories
    # sharing the same role (avoids duplicate `# name — role` titles).
    title_prefixes = _compute_title_prefixes(scaffold)

    for item in scaffold:
        if not isinstance(item, Mapping):
            continue
        rel_path = str(item.get("path", "") or "")
        doc_path_str = str(item.get("doc_path", "") or "")
        if not doc_path_str.startswith("project_docs/"):
            continue
        if allowed_keys is not None:
            key = _normalize_filter_key(rel_path)
            doc_key = _normalize_filter_key(doc_path_str)
            if key not in allowed_keys and doc_key not in allowed_keys:
                continue

        rel_doc = doc_path_str[len("project_docs/"):]
        target = docs_root.joinpath(*PurePosixPath(rel_doc).parts)
        if target.exists() and not overwrite:
            skipped_existing.append(doc_path_str)
            continue

        content = generate_document_from_scaffold(
            item,
            project_root,
            timestamp=ts,
            valid_doc_paths=valid_doc_paths,
            title_prefix=title_prefixes.get(rel_path, ""),
        )
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            contract.atomic_write_utf8(target, content)
        written.append(doc_path_str)

    return {
        "ok": True,
        "dry_run": dry_run,
        "overwrite": overwrite,
        "scaffold_path": scaffold_path.as_posix(),
        "project_root": project_root.as_posix(),
        "written_count": len(written),
        "skipped_existing_count": len(skipped_existing),
        "written": written,
        "skipped_existing": skipped_existing,
    }


def _parse_paths_arg(values: Sequence[str] | None) -> list[str] | None:
    if not values:
        return None
    out: list[str] = []
    for raw in values:
        for part in raw.split(","):
            cleaned = part.strip()
            if cleaned:
                out.append(cleaned)
    return out or None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Batch-generate project_docs/*.md from a sync_project_docs --scaffold-dump JSON file"
    )
    parser.add_argument("--scaffold", required=True, help="path to scaffold JSON from --scaffold-dump")
    parser.add_argument("--project-root", default=".", help="project root directory")
    parser.add_argument(
        "--paths",
        nargs="+",
        help="optional directory or doc paths to filter (space- or comma-separated)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="overwrite existing project_docs/*.md files (default skips existing)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="preview which files would be generated without writing",
    )
    parser.add_argument("--json", action="store_true", help="emit one JSON object")
    args = parser.parse_args(argv)

    result = generate_from_scaffold_file(
        Path(args.scaffold).resolve(),
        Path(args.project_root).resolve(),
        paths_filter=_parse_paths_arg(args.paths),
        overwrite=args.overwrite,
        dry_run=args.dry_run,
    )
    if args.json:
        sys.stdout.write(contract.stable_json_dumps(result))
    else:
        action = "拟生成" if args.dry_run else "已生成"
        print(
            f"gen_docs_from_scaffold: {action} {result['written_count']} 份文档，"
            f"跳过已存在 {result['skipped_existing_count']} 份。"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
