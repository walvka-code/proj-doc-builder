# -*- coding: utf-8 -*-
"""Validate one generated ``project_docs`` document against its source directory.

The validator keeps the historical positional document argument and
``--source-dir``/``--strict``/``--json`` options, while adding explicit roots and
standard/placeholder profiles.  Structural (critical) failures always produce a
non-zero CLI status; ``--strict`` also makes editorial failures fatal.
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
import concurrent.futures
import functools
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Sequence
from urllib.parse import unquote

import proj_doc_config
from project_docs_contract import (
    LinkDisposition,
    PathValidationError,
    ProjectDocsContractError,
    StrictUtf8Error,
    discover_active_markdown_paths,
    parse_markdown_links,
    read_utf8,
    stable_json_dumps,
    validate_manifest_relative_path,
)

EXIT_OK = 0
EXIT_VALIDATION_FAILED = 1
EXIT_CRITICAL_ERROR = 2
RESULT_SCHEMA_VERSION = 1

PROFILE_AUTO = "auto"
PROFILE_STANDARD = "standard"
PROFILE_PLACEHOLDER = "placeholder"
PROFILES = (PROFILE_AUTO, PROFILE_STANDARD, PROFILE_PLACEHOLDER)

BANNED_WORDS = [
    "工具文件",
    "辅助函数",
    "辅助功能",
    "杂项",
    "其他文件",
    "各种工具",
    "一些常量",
    "一些函数",
    "一些类",
    "杂项文件",
    "核心业务逻辑与基础设施功能",
    "规范化的接口抽象",
    "高可用与高一致性",
    "接受全流程自动化测试与验证",
    "范围内的具体实现或资料",
    "向上承接上级模块调度",
    "输出对应的代码或数据产物",
    "承载该子模块的具体实现",
    "提供目录归属、公共基础设施与配置支撑",
    "性能良好",
    "性能优异",
    "高可靠性与高可用性",
    "提供必要的支撑功能",
    "相关数据与状态管理",
    "相关性能与资源特征",
]
DEFAULT_ARCHITECTURE_TERMS = (
    "子系统",
    "协议栈",
    "模块",
    "组件",
    "算法",
    "固件",
    "PC 端",
    "测试层",
    "数据层",
    "接口层",
)
DEFAULT_RELATION_TERMS = (
    "上游",
    "下游",
    "依赖",
    "调用",
    "协作",
    "输入",
    "输出",
    "数据流",
    "提供",
    "使用",
    "传递",
    "导出",
    "被",
)
STATUS_ICONS = ("✅", "🔶", "⬜", "📦", "❓")
# Kept for callers that imported this historical module-level constant.
PY_EXTENSIONS = {".py", ".pyx", ".pyi"}
EXCLUDED_SOURCE_DIRS = set(proj_doc_config.DEFAULT_EXCLUDE_NAMES)
CRITICAL_CHECK_IDS = frozenset({1, 4, 5, 8, 9})

_TABLE_SEPARATOR_RE = re.compile(r"^:?-{3,}:?$")
_INVALID_PERCENT_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_LINK_CELL_RE = re.compile(
    r"^\s*\[([^\]\r\n]*)\]\(\s*"
    r"(<[^>\r\n]*>|[^\s)]+)"
    r"(?:\s+(?:\"[^\"\r\n]*\"|'[^'\r\n]*'|\([^()\r\n]*\)))?\s*\)\s*$"
)


@dataclass(frozen=True)
class _ValidationContext:
    doc_path: Path
    docs_root: Path
    doc_relative: str
    project_root: Path
    source_dir: Path | None
    source_files: tuple[str, ...] | None
    source_subdirs: tuple[str, ...] | None
    profile: str
    profile_mismatch: str | None = None
    virtual_source: bool = False
    is_boundary: bool = False
    project_config: proj_doc_config.ProjectDocConfig = proj_doc_config.DEFAULT_CONFIG


@dataclass(frozen=True)
class _TableRow:
    cells: tuple[str, ...]
    raw: str
    line_number: int


@dataclass(frozen=True)
class _ManifestRow:
    name: str
    row: _TableRow
    link_target: str | None


def _section(content: str, heading: str) -> str | None:
    """Extract a level-two Markdown section by its exact heading."""

    pattern = rf"^##[ \t]+{re.escape(heading)}[ \t]*\r?\n(.*?)(?=^##[ \t]+|\Z)"
    match = re.search(pattern, content, re.MULTILINE | re.DOTALL)
    return match.group(1).strip() if match else None


def _section_any(content: str, headings: Sequence[str]) -> str | None:
    for heading in headings:
        section_text = _section(content, heading)
        if section_text is not None:
            return section_text
    return None


def _strip_markdown(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"^[ \t]*(?:>|[-*+]\s+|\d+[.)]\s+)", "", text, flags=re.MULTILINE)
    text = text.replace("**", "").replace("__", "").replace("~~", "")
    return re.sub(r"\s+", " ", text).strip()


_ABBREVIATION_DOT_RE = re.compile(
    r"\b(?:e\.g|i\.e|et\s+al|etc|vs|fig|sec|no|dr|mr|mrs|ms|prof|inc|ltd|cf|approx|ref|vol|ch|pp)\.(?=\s|$|[）\)\"\'”’])",
    re.IGNORECASE,
)
_INTERNAL_DOT_RE = re.compile(r"(?<=[A-Za-z0-9_])\.(?=[A-Za-z0-9_])")
_URL_SCHEME_STRIP_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
_WINDOWS_ABS_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9+._-])[A-Za-z]:(?:\\|/(?!/))[^\s`\"'<>|)]*"
)


def _sentence_count(text: str) -> int:
    clean = _strip_markdown(text)
    if not clean:
        return 0
    protected = _ABBREVIATION_DOT_RE.sub(
        lambda m: m.group(0).replace(".", "\uE000"), clean
    )
    protected = _INTERNAL_DOT_RE.sub("\uE000", protected)
    fragments = re.split(r"(?:[。！？!?]+|\.(?=\s|$|[）\)\"\'”’]))", protected)
    return sum(1 for fragment in fragments if re.search(r"[\w㐀-鿿]", fragment))


def _absolute_path_advisories(content: str, *, max_items: int = 5) -> list[dict[str, Any]]:
    """Detect host-specific Windows drive absolute paths in document body (D1)."""

    advisories: list[dict[str, Any]] = []
    for line_number, line in enumerate(content.splitlines(), 1):
        stripped = _URL_SCHEME_STRIP_RE.sub(" ", line)
        for match in _WINDOWS_ABS_PATH_RE.finditer(stripped):
            matched = match.group(0)
            advisories.append(
                {
                    "code": "absolute-path-in-body",
                    "severity": "advisory",
                    "line": line_number,
                    "match": matched,
                    "message": (
                        f"文档体第 {line_number} 行包含宿主机绝对路径 {matched!r}，"
                        "建议改用项目相对路径"
                    ),
                }
            )
            if len(advisories) >= max_items:
                return advisories
    return advisories


def _split_table_cells(line: str) -> tuple[str, ...] | None:
    stripped = line.strip()
    if not stripped.startswith("|"):
        return None
    if stripped.endswith("|"):
        stripped = stripped[1:-1]
    else:
        stripped = stripped[1:]
    cells = tuple(
        part.replace(r"\|", "|").strip() for part in re.split(r"(?<!\\)\|", stripped)
    )
    return cells if cells else None


def _unwrap_formatting(value: str) -> str:
    value = value.strip()
    changed = True
    while changed:
        changed = False
        for marker in ("**", "__"):
            if value.startswith(marker) and value.endswith(marker) and len(value) >= 4:
                value = value[len(marker) : -len(marker)].strip()
                changed = True
    if value.startswith("`") and value.endswith("`") and value.count("`") == 2:
        value = value[1:-1].strip()
    return value


def _cell_label_and_target(cell: str) -> tuple[str, str | None]:
    value = cell.strip()
    for marker in ("**", "__"):
        if value.startswith(marker) and value.endswith(marker):
            value = value[len(marker) : -len(marker)].strip()
    match = _LINK_CELL_RE.fullmatch(value)
    if match is not None:
        return _unwrap_formatting(match.group(1)), match.group(2)
    return _unwrap_formatting(value), None


def _table_rows(section_text: str, headers: set[str]) -> list[_TableRow]:
    rows: list[_TableRow] = []
    for line_number, line in enumerate(section_text.splitlines(), 1):
        cells = _split_table_cells(line)
        if not cells:
            continue
        if all(_TABLE_SEPARATOR_RE.fullmatch(cell.replace(" ", "")) for cell in cells):
            continue
        first_label, _ = _cell_label_and_target(cells[0])
        if first_label.strip() in headers:
            continue
        rows.append(_TableRow(cells=cells, raw=line, line_number=line_number))
    return rows


def _manifest_rows(
    section_text: str,
    *,
    kind: str,
    headers: set[str],
) -> tuple[list[_ManifestRow], list[str]]:
    manifest_rows: list[_ManifestRow] = []
    issues: list[str] = []
    for row in _table_rows(section_text, headers):
        label, target = _cell_label_and_target(row.cells[0])
        if kind == "file":
            if not label or label in {".", ".."} or "/" in label or "\\" in label:
                issues.append(f"表格第 {row.line_number} 行文件名无效: {label!r}")
                continue
            name = label
        else:
            if not label.endswith("/"):
                issues.append(
                    f"表格第 {row.line_number} 行子目录必须以 / 结尾: {label!r}"
                )
                continue
            name = label[:-1]
            if not name or name in {".", ".."} or "/" in name or "\\" in name:
                issues.append(f"表格第 {row.line_number} 行子目录名无效: {label!r}")
                continue
        manifest_rows.append(_ManifestRow(name=name, row=row, link_target=target))
    return manifest_rows, issues


def _is_below(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _path_text(value: str | os.PathLike[str], label: str) -> str:
    raw = os.fspath(value)
    if not isinstance(raw, str):
        raise PathValidationError(f"{label}必须是文本路径")
    if not raw or "\0" in raw:
        raise PathValidationError(f"{label}为空或包含 NUL")
    return raw


def _resolve_directory(value: str | os.PathLike[str], label: str) -> Path:
    raw = _path_text(value, label)
    try:
        resolved = Path(raw).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise PathValidationError(f"{label}不存在或不可解析: {raw}") from exc
    if not resolved.is_dir():
        raise PathValidationError(f"{label}不是目录: {raw}")
    return resolved


def _entry_is_link_like(entry: os.DirEntry[str]) -> bool:
    """True when a directory entry may redirect elsewhere (symlink/reparse point).

    Plain entries inside an already-resolved directory cannot escape the project
    root, so callers may skip the expensive ``resolve(strict=True)`` for them.
    """
    if entry.is_symlink():
        return True
    try:
        info = entry.stat(follow_symlinks=False)
    except OSError:
        return True  # be conservative: an unreadable entry needs the full check
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _infer_docs_root(candidate: Path) -> Path:
    lexical = candidate if candidate.is_absolute() else Path.cwd() / candidate
    lexical = lexical.absolute()
    for parent in lexical.parents:
        if parent.name == "project_docs" and parent.is_dir():
            return parent.resolve(strict=True)

    default_root = Path.cwd() / "project_docs"
    if default_root.is_dir():
        resolved_default = default_root.resolve(strict=True)
        try:
            candidate.resolve(strict=False).relative_to(resolved_default)
            return resolved_default
        except (OSError, RuntimeError, ValueError):
            pass
    raise PathValidationError(
        "文档必须位于可识别的 project_docs 根目录内；请显式传入 --project-docs"
    )


def _candidate_under_root(raw: str, root: Path) -> Path:
    supplied = Path(raw)
    if supplied.is_absolute():
        return supplied

    cwd_candidate = Path.cwd() / supplied
    try:
        if _is_below(cwd_candidate.resolve(strict=False), root):
            return cwd_candidate
    except (OSError, RuntimeError):
        pass

    portable = raw.replace("\\", "/")
    pure = PurePosixPath(portable)
    if pure.parts and pure.parts[0] == root.name:
        pure = PurePosixPath(*pure.parts[1:])
    return root.joinpath(*pure.parts)


def _resolve_document(
    doc_path: str | os.PathLike[str],
    project_docs_dir: str | os.PathLike[str] | None,
) -> tuple[Path, Path, str]:
    raw = _path_text(doc_path, "文档路径")
    root = (
        _resolve_directory(project_docs_dir, "project_docs 根目录")
        if project_docs_dir is not None
        else _infer_docs_root(Path(raw))
    )
    candidate = _candidate_under_root(raw, root)
    try:
        lexical_resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise PathValidationError(f"文档不可解析: {raw}") from exc
    if not _is_below(lexical_resolved, root):
        raise PathValidationError(f"文档路径越界: {raw}")
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError:
        raise
    except (OSError, RuntimeError) as exc:
        raise PathValidationError(f"文档不可解析: {raw}") from exc
    if not resolved.is_file():
        raise PathValidationError(f"文档不是普通文件: {raw}")
    if not _is_below(resolved, root):
        raise PathValidationError(f"文档路径越界: {raw}")
    relative = resolved.relative_to(root).as_posix()
    validate_manifest_relative_path(relative)
    return resolved, root, relative


def _resolve_source_directory(
    source_dir: str | os.PathLike[str],
    project_root: Path,
    docs_root: Path,
) -> Path:
    raw = _path_text(source_dir, "源目录")
    supplied = Path(raw)
    candidate = supplied if supplied.is_absolute() else Path.cwd() / supplied
    try:
        cwd_resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        cwd_resolved = None

    if supplied.is_absolute():
        try:
            lexical_resolved = supplied.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise PathValidationError(f"源目录不可解析: {raw}") from exc
        if not _is_below(lexical_resolved, project_root):
            raise PathValidationError(f"源目录越过项目根目录: {raw}")
    elif cwd_resolved is None or not _is_below(cwd_resolved, project_root):
        portable = PurePosixPath(raw.replace("\\", "/"))
        if portable.parts and portable.parts[0] == project_root.name:
            portable = PurePosixPath(*portable.parts[1:])
        candidate = project_root.joinpath(*portable.parts)

    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise PathValidationError(f"源目录不存在或不可解析: {raw}") from exc
    if not resolved.is_dir():
        raise PathValidationError(f"源目录不是目录: {raw}")
    if not _is_below(resolved, project_root):
        raise PathValidationError(f"源目录越过项目根目录: {raw}")
    if _is_below(resolved, docs_root):
        raise PathValidationError(f"源目录不能位于 project_docs 内: {raw}")
    return resolved


def _source_inventory(
    source_dir: Path,
    project_root: Path,
    *,
    config: proj_doc_config.ProjectDocConfig | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    files: list[str] = []
    subdirs: list[str] = []
    effective_config = (
        config
        if config is not None
        else proj_doc_config.load_project_config(project_root)
    )
    try:
        entries = sorted(source_dir.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise PathValidationError(f"无法读取源目录: {source_dir}") from exc

    for entry in entries:
        name = entry.name
        if name.startswith("."):
            continue
        # ``source_dir`` is already resolved and verified to sit under
        # ``project_root``; a plain entry (neither symlink nor reparse point)
        # therefore cannot escape the project, so the per-entry
        # ``resolve(strict=True)`` syscall is only needed for link-like entries.
        if _entry_is_link_like(entry):
            try:
                resolved = entry.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise PathValidationError(f"源目录项不可解析: {entry}") from exc
            if not _is_below(resolved, project_root):
                raise PathValidationError(f"源目录项越过项目根目录: {entry}")
            is_file = resolved.is_file()
            is_dir = resolved.is_dir()
        else:
            resolved = source_dir / name
            is_file = entry.is_file()
            is_dir = entry.is_dir()
        if is_file:
            if source_dir == project_root and name.casefold() == "claude.md":
                continue
            files.append(name)
        elif is_dir:
            rel_posix = resolved.relative_to(project_root).as_posix()
            if name not in EXCLUDED_SOURCE_DIRS and not proj_doc_config.should_exclude_directory(
                name,
                rel_posix,
                config=effective_config,
            ):
                subdirs.append(name)
    return tuple(files), tuple(subdirs)


def _content_is_placeholder(content: str) -> bool:
    status = _section(content, "状态") or ""
    return "⬜" in status or "占位目录" in content or "当前为占位" in content


def _source_is_placeholder(
    files: tuple[str, ...] | None,
    subdirs: tuple[str, ...] | None,
) -> bool | None:
    if files is None or subdirs is None:
        return None
    return proj_doc_config.is_placeholder_directory(files, subdirs)


def _select_profile(
    requested: str,
    content: str,
    files: tuple[str, ...] | None,
    subdirs: tuple[str, ...] | None,
) -> tuple[str, str | None]:
    if requested not in PROFILES:
        raise ValueError(f"未知 profile: {requested!r}")
    source_placeholder = _source_is_placeholder(files, subdirs)
    mismatch: str | None = None

    if requested == PROFILE_AUTO:
        if source_placeholder is not None:
            profile = PROFILE_PLACEHOLDER if source_placeholder else PROFILE_STANDARD
        else:
            profile = (
                PROFILE_PLACEHOLDER
                if _content_is_placeholder(content)
                else PROFILE_STANDARD
            )
    else:
        profile = requested

    if profile == PROFILE_PLACEHOLDER and source_placeholder is False:
        mismatch = "placeholder profile 与含实质文件或子目录的源目录不一致"
    return profile, mismatch


def _resolve_virtual_source_directory(
    source_dir: str | os.PathLike[str],
    project_root: Path,
    docs_root: Path,
) -> Path:
    raw = os.fspath(source_dir)
    if not raw or "\0" in raw:
        raise PathValidationError("源目录为空或包含 NUL 字节")
    supplied = Path(raw)
    if supplied.is_absolute():
        candidate = Path(os.path.normpath(str(supplied)))
    else:
        portable = PurePosixPath(raw.replace("\\", "/"))
        if portable.parts and portable.parts[0] == project_root.name:
            portable = PurePosixPath(*portable.parts[1:])
        candidate = Path(os.path.normpath(str(project_root.joinpath(*portable.parts))))
    if not _is_below(candidate, project_root):
        raise PathValidationError(f"源目录越过项目根目录: {raw}")
    if _is_below(candidate, docs_root):
        raise PathValidationError(f"源目录不能位于 project_docs 内: {raw}")
    return candidate


def _build_context(
    doc_path: str | os.PathLike[str],
    source_dir: str | os.PathLike[str] | None,
    *,
    profile: str,
    project_docs_dir: str | os.PathLike[str] | None,
    project_root: str | os.PathLike[str] | None,
    source_inventory: tuple[Sequence[str], Sequence[str]] | None = None,
    project_config: proj_doc_config.ProjectDocConfig | None = None,
) -> tuple[_ValidationContext, str]:
    resolved_doc, docs_root, relative_doc = _resolve_document(
        doc_path, project_docs_dir
    )
    content = read_utf8(resolved_doc)

    resolved_project_root = (
        _resolve_directory(project_root, "项目根目录")
        if project_root is not None
        else docs_root.parent
    )
    if not _is_below(docs_root, resolved_project_root):
        raise PathValidationError("project_docs 根目录越过项目根目录")

    effective_config = (
        project_config
        if project_config is not None
        else proj_doc_config.load_project_config(resolved_project_root)
    )

    resolved_source: Path | None = None
    source_files: tuple[str, ...] | None = None
    source_subdirs: tuple[str, ...] | None = None
    virtual_source = False
    raw_source_files: tuple[str, ...] | None = None
    if source_inventory is not None:
        if source_dir is None:
            raise PathValidationError("提供 source_inventory 时必须同时提供 source_dir")
        resolved_source = _resolve_virtual_source_directory(
            source_dir,
            resolved_project_root,
            docs_root,
        )
        raw_source_files = tuple(sorted(str(name) for name in source_inventory[0]))
        is_root_dir = resolved_source == resolved_project_root
        source_files = tuple(
            name
            for name in raw_source_files
            if not name.startswith(".")
            and not (is_root_dir and name.casefold() == "claude.md")
        )
        rel_dir = (
            ""
            if is_root_dir
            else resolved_source.relative_to(resolved_project_root).as_posix()
        )
        filtered_subdirs: list[str] = []
        for raw_sub in sorted(str(name) for name in source_inventory[1]):
            if raw_sub.startswith(".") or raw_sub in EXCLUDED_SOURCE_DIRS:
                continue
            child_rel = raw_sub if not rel_dir else f"{rel_dir}/{raw_sub}"
            if proj_doc_config.should_exclude_directory(
                raw_sub,
                child_rel,
                config=effective_config,
            ):
                continue
            filtered_subdirs.append(raw_sub)
        source_subdirs = tuple(filtered_subdirs)
        virtual_source = True
    elif source_dir is not None:
        resolved_source = _resolve_source_directory(
            source_dir,
            resolved_project_root,
            docs_root,
        )
        source_files, source_subdirs = _source_inventory(
            resolved_source,
            resolved_project_root,
            config=effective_config,
        )
        raw_source_files = source_files

    is_boundary = (
        resolved_source is not None
        and resolved_source != resolved_project_root
        and raw_source_files is not None
        and any(name.casefold() == "claude.md" for name in raw_source_files)
    )

    selected_profile, mismatch = _select_profile(
        profile,
        content,
        source_files,
        source_subdirs,
    )
    return (
        _ValidationContext(
            doc_path=resolved_doc,
            docs_root=docs_root,
            doc_relative=relative_doc,
            project_root=resolved_project_root,
            source_dir=resolved_source,
            source_files=source_files,
            source_subdirs=source_subdirs,
            profile=selected_profile,
            profile_mismatch=mismatch,
            virtual_source=virtual_source,
            is_boundary=is_boundary,
            project_config=effective_config,
        ),
        content,
    )


def _legacy_inventory(
    source_dir: str | os.PathLike[str] | None,
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    if source_dir is None:
        return None
    source = _resolve_directory(source_dir, "源目录")
    return _source_inventory(source, source)


def _inventory_for_check(
    source_dir: str | os.PathLike[str] | None,
    context: _ValidationContext | None,
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    if context is not None:
        if context.source_files is None or context.source_subdirs is None:
            return None
        return context.source_files, context.source_subdirs
    return _legacy_inventory(source_dir)


def _duplicates(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    return sorted(duplicates)


def _decode_source_link_target(target: str, context: _ValidationContext) -> Path:
    cleaned = target.strip()
    if cleaned.startswith("<") or cleaned.endswith(">"):
        if not (cleaned.startswith("<") and cleaned.endswith(">")):
            raise PathValidationError("文件链接的尖括号不匹配")
        cleaned = cleaned[1:-1].strip()
    path_text = cleaned.partition("#")[0].partition("?")[0]
    if not path_text or _INVALID_PERCENT_RE.search(path_text):
        raise PathValidationError("文件链接为空或包含非法百分号转义")
    try:
        decoded = unquote(path_text, encoding="utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise PathValidationError("文件链接包含非 UTF-8 转义") from exc
    if (
        "\0" in decoded
        or "\\" in decoded
        or decoded.startswith("/")
        or decoded.startswith("//")
        or _URI_SCHEME_RE.match(decoded)
        or PureWindowsPath(decoded).drive
    ):
        raise PathValidationError("文件链接不是安全的项目内相对路径")
    if context.virtual_source:
        resolved = Path(
            os.path.normpath(
                str(context.doc_path.parent.joinpath(*PurePosixPath(decoded).parts))
            )
        )
        if not _is_below(resolved, context.project_root):
            raise PathValidationError("文件链接目标越过项目根目录")
        return resolved
    try:
        resolved = context.doc_path.parent.joinpath(
            *PurePosixPath(decoded).parts
        ).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise PathValidationError("文件链接目标不存在或不可解析") from exc
    if not _is_below(resolved, context.project_root):
        raise PathValidationError("文件链接目标越过项目根目录")
    return resolved


def _validate_file_row_links(
    rows: Sequence[_ManifestRow],
    context: _ValidationContext,
) -> list[str]:
    if context.source_dir is None:
        return []
    issues: list[str] = []
    known_files = set(context.source_files or ())
    for item in rows:
        if item.link_target is None:
            continue
        try:
            actual_target = _decode_source_link_target(item.link_target, context)
            if context.virtual_source:
                if item.name not in known_files:
                    raise PathValidationError("文件链接目标不存在或不可解析")
                expected_target = Path(
                    os.path.normpath(str(context.source_dir / item.name))
                )
            else:
                expected_target = (context.source_dir / item.name).resolve(strict=True)
        except (OSError, ProjectDocsContractError, ValueError) as exc:
            issues.append(f"文件 {item.name!r} 的链接无效: {exc}")
            continue
        if actual_target != expected_target:
            issues.append(f"文件 {item.name!r} 的链接未指向对应源码文件")
    return issues


def check_1_file_table(
    content: str,
    source_dir: str | os.PathLike[str] | None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check that the file manifest exactly matches immediate source files."""

    section_text = _section(content, "文件清单")
    if section_text is None:
        return False, "缺少 ## 文件清单 段"
    inventory = _inventory_for_check(source_dir, context)
    if inventory is None:
        return False, "未提供源目录，无法精确核验文件清单"

    rows, issues = _manifest_rows(
        section_text,
        kind="file",
        headers={"文件", "文件名"},
    )
    actual_files = set(inventory[0])
    listed_names = [row.name for row in rows]
    duplicate_names = _duplicates(listed_names)
    missing = sorted(actual_files - set(listed_names))
    extra = sorted(set(listed_names) - actual_files)
    if duplicate_names:
        issues.append(f"重复文件: {', '.join(duplicate_names)}")
    if missing:
        issues.append(f"遗漏文件: {', '.join(missing)}")
    if extra:
        issues.append(f"多余文件: {', '.join(extra)}")
    if context is not None:
        issues.extend(_validate_file_row_links(rows, context))
    if issues:
        return False, "; ".join(issues)
    return True, f"文件清单与源目录精确一致（{len(actual_files)} 个文件）"


def check_2_overview(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check profile-specific overview requirements."""

    del source_dir
    section_text = _section(content, "概述")
    if not section_text:
        return False, "缺少 ## 概述 段"
    profile = context.profile if context is not None else PROFILE_STANDARD
    sentences = _sentence_count(section_text)
    if profile == PROFILE_PLACEHOLDER:
        if sentences < 1 or "占位" not in _strip_markdown(section_text):
            return False, "placeholder 概述需明确说明占位状态"
        return True, f"placeholder 概述 {sentences} 句话"
    if sentences < 8:
        return False, f"标准概述为 {sentences} 句话（v4.5 起需 ≥8 句）"
    return True, f"标准概述 {sentences} 句话"


def _valid_placeholder_role_link(
    section_text: str,
    context: _ValidationContext | None,
) -> tuple[bool, str | None]:
    if context is None:
        return False, None
    links = parse_markdown_links(
        section_text,
        source_doc=context.doc_path,
        docs_root=context.docs_root,
    )
    if not links:
        return False, None
    for link in links:
        if link.disposition is LinkDisposition.INVALID:
            return False, f"系统角色链接不安全: {link.raw_target}"
        if link.disposition is LinkDisposition.LOCAL_DOCUMENT and link.exists is False:
            return False, f"系统角色链接不存在: {link.raw_target}"
    return (
        any(
            link.disposition is LinkDisposition.LOCAL_DOCUMENT and link.exists
            for link in links
        ),
        None,
    )


def check_3_system_role(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check that system-role prose is substantive for its profile."""

    del source_dir
    section_text = _section(content, "系统角色")
    if not section_text:
        return False, "缺少 ## 系统角色 段"
    clean = _strip_markdown(section_text)
    profile = context.profile if context is not None else PROFILE_STANDARD
    if profile == PROFILE_PLACEHOLDER:
        has_valid_link, link_error = _valid_placeholder_role_link(section_text, context)
        if link_error:
            return False, link_error
        if has_valid_link or len(clean) >= 8:
            return True, "placeholder 系统角色已提供简要定位或父文档链接"
        return False, "placeholder 系统角色为空或缺少有效父文档链接"

    if len(clean) < 50:
        return False, f"系统角色过于简短（{len(clean)} 字符，需 >= 50）"
    val_cfg = (
        context.project_config.validation
        if context is not None
        else proj_doc_config.DEFAULT_CONFIG.validation
    )
    architecture_terms = (
        val_cfg.architecture_terms
        if val_cfg.architecture_terms
        else DEFAULT_ARCHITECTURE_TERMS + val_cfg.extra_architecture_terms
    )
    relation_terms = (
        val_cfg.relation_terms
        if val_cfg.relation_terms
        else DEFAULT_RELATION_TERMS + val_cfg.extra_relation_terms
    )
    backtick_entities = set(re.findall(r"`([^`\r\n]+)`", section_text))
    has_arch = any(term in clean for term in architecture_terms) or (
        len(backtick_entities) >= 2
    )
    if not has_arch:
        return False, "系统角色未说明所属子系统、协议层或模块"
    if not any(term in clean for term in relation_terms):
        return False, "系统角色未说明输入输出、依赖或上下游协作关系"
    return True, f"系统角色包含实质架构定位与协作关系（{len(clean)} 字符）"


def _expected_child_doc(context: _ValidationContext, child_name: str) -> str:
    if context.doc_relative in ("index.md", ""):
        return f"{child_name}.md"
    current_without_suffix = context.doc_relative[: -len(".md")]
    return PurePosixPath(current_without_suffix, f"{child_name}.md").as_posix()


def _validate_subdir_links(
    rows: Sequence[_ManifestRow],
    context: _ValidationContext,
) -> list[str]:
    issues: list[str] = []
    for item in rows:
        links = parse_markdown_links(
            item.row.raw,
            source_doc=context.doc_path,
            docs_root=context.docs_root,
        )
        if len(links) != 1:
            issues.append(f"子目录 {item.name!r} 必须且只能有一个 Markdown 文档链接")
            continue
        link = links[0]
        expected = _expected_child_doc(context, item.name)
        if link.disposition is LinkDisposition.INVALID:
            issues.append(f"子目录 {item.name!r} 链接不安全: {link.reason}")
        elif link.disposition is not LinkDisposition.LOCAL_DOCUMENT:
            issues.append(f"子目录 {item.name!r} 未链接本地 Markdown 文档")
        elif link.project_relative_path != expected:
            issues.append(
                f"子目录 {item.name!r} 链接目标错误: "
                f"{link.project_relative_path!r}，应为 {expected!r}"
            )
        elif link.exists is not True:
            issues.append(f"子目录 {item.name!r} 文档不存在: {expected}")
    return issues


def check_4_subdir_table(
    content: str,
    source_dir: str | os.PathLike[str] | None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check source subdirectories and their exact Markdown document links."""

    if context is not None and context.is_boundary:
        return True, "N/A（boundary 目录，子目录不在同步范围）"
    inventory = _inventory_for_check(source_dir, context)
    if inventory is None:
        return False, "未提供源目录，无法精确核验子目录清单"
    actual_subdirs = set(inventory[1])
    section_text = _section_any(content, ("子目录", "子目录清单"))
    if section_text is None:
        if actual_subdirs:
            return False, f"有 {len(actual_subdirs)} 个子目录但缺少 ## 子目录 段"
        return True, "N/A（源目录无子目录）"

    rows, issues = _manifest_rows(
        section_text,
        kind="subdir",
        headers={"子目录", "目录"},
    )
    listed_names = [row.name for row in rows]
    duplicate_names = _duplicates(listed_names)
    missing = sorted(actual_subdirs - set(listed_names))
    extra = sorted(set(listed_names) - actual_subdirs)
    if duplicate_names:
        issues.append(f"重复子目录: {', '.join(duplicate_names)}")
    if missing:
        issues.append(f"遗漏子目录: {', '.join(missing)}")
    if extra:
        issues.append(f"多余子目录: {', '.join(extra)}")
    if context is not None:
        issues.extend(_validate_subdir_links(rows, context))
    elif actual_subdirs:
        issues.append("缺少文档上下文，无法精确核验子目录 Markdown 链接")
    if issues:
        return False, "; ".join(issues)
    if not actual_subdirs:
        return True, "N/A（源目录无子目录）"
    return True, f"子目录清单及链接精确一致（{len(actual_subdirs)} 个子目录）"


def check_5_status(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check status marker and profile consistency."""

    del source_dir
    section_text = _section(content, "状态")
    if not section_text:
        return False, "缺少 ## 状态 段"
    if context is not None and context.profile_mismatch:
        return False, context.profile_mismatch
    icons = [icon for icon in STATUS_ICONS if icon in section_text]
    if len(icons) != 1:
        return False, f"状态段必须且只能包含一个有效图标（{'/'.join(STATUS_ICONS)}）"
    profile = context.profile if context is not None else PROFILE_STANDARD
    icon = icons[0]
    if profile == PROFILE_PLACEHOLDER and icon != "⬜":
        return False, "placeholder profile 必须使用 ⬜ 占位状态"
    if profile == PROFILE_STANDARD and icon == "⬜":
        return False, "standard profile 不能使用 ⬜ 占位状态"
    return True, f"状态与 {profile} profile 一致: {icon}"


def _collect_ast_symbols(
    stmts: Sequence[ast.stmt],
    symbols: set[str],
    *,
    inside_class: bool = False,
) -> None:
    """Collect module top-level definitions, class members, and imports without entering function bodies."""

    for node in stmts:
        if isinstance(node, ast.ClassDef):
            symbols.add(node.name)
            _collect_ast_symbols(node.body, symbols, inside_class=True)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    symbols.add(target.id)
                    if not inside_class and target.id == "__all__":
                        if isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
                            for elt in node.value.elts:
                                if isinstance(elt, ast.Constant) and isinstance(
                                    elt.value, str
                                ):
                                    symbols.add(elt.value)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name):
                symbols.add(node.target.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                if name and name != "*":
                    symbols.add(name)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                name = alias.asname or alias.name
                if name and name != "*":
                    symbols.add(name)
        elif isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While)):
            _collect_ast_symbols(node.body, symbols, inside_class=inside_class)
            _collect_ast_symbols(node.orelse, symbols, inside_class=inside_class)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            _collect_ast_symbols(node.body, symbols, inside_class=inside_class)
        elif isinstance(node, ast.Try):
            _collect_ast_symbols(node.body, symbols, inside_class=inside_class)
            for handler in node.handlers:
                _collect_ast_symbols(handler.body, symbols, inside_class=inside_class)
            _collect_ast_symbols(node.orelse, symbols, inside_class=inside_class)
            _collect_ast_symbols(node.finalbody, symbols, inside_class=inside_class)
        elif hasattr(ast, "TryStar") and isinstance(node, ast.TryStar):
            _collect_ast_symbols(node.body, symbols, inside_class=inside_class)
            for handler in node.handlers:
                _collect_ast_symbols(handler.body, symbols, inside_class=inside_class)
            _collect_ast_symbols(node.orelse, symbols, inside_class=inside_class)
            _collect_ast_symbols(node.finalbody, symbols, inside_class=inside_class)
        elif hasattr(ast, "Match") and isinstance(node, ast.Match):
            for case in node.cases:
                _collect_ast_symbols(case.body, symbols, inside_class=inside_class)


@functools.lru_cache(maxsize=2048)
def _extract_ast_symbols_cached(
    path_str: str,
    mtime_ns: int,
    size: int,
) -> frozenset[str]:
    del mtime_ns, size
    try:
        source_code = Path(path_str).read_text(encoding="utf-8")
        tree = ast.parse(source_code, filename=path_str)
    except Exception:
        return frozenset()
    symbols: set[str] = set()
    _collect_ast_symbols(tree.body, symbols)
    return frozenset(symbols)


def _extract_ast_symbols(source_file: Path) -> set[str]:
    try:
        st = source_file.stat()
    except OSError:
        return set()
    return set(_extract_ast_symbols_cached(str(source_file), st.st_mtime_ns, st.st_size))


def _is_pure_reexport_init(source_file: Path) -> bool:
    """Return True when ``__init__.py`` has imports/re-exports and no local def/class."""

    try:
        source_code = source_file.read_text(encoding="utf-8")
        tree = ast.parse(source_code, filename=str(source_file))
    except Exception:
        return False
    has_import = False
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            return False
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            has_import = True
    return has_import


def check_6_symbol_table(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check key symbols and verify their AST presence in source files."""

    profile = context.profile if context is not None else PROFILE_STANDARD
    if profile == PROFILE_PLACEHOLDER:
        return True, "N/A（placeholder 不强制关键符号）"

    inventory = _inventory_for_check(source_dir, context)
    is_python_package = inventory is not None and "__init__.py" in inventory[0]
    if not is_python_package:
        return True, "N/A（非 Python 包）"
    py_files = [name for name in inventory[0] if name.casefold().endswith(".py")]
    only_init_py = len(py_files) == 1 and py_files[0].casefold() == "__init__.py"
    pure_reexport = False
    if only_init_py and context is not None and context.source_dir is not None:
        if context.virtual_source:
            pure_reexport = True
        else:
            init_file = context.source_dir / py_files[0]
            if init_file.is_file() and _is_pure_reexport_init(init_file):
                pure_reexport = True
    section_text = _section(content, "关键符号")
    if not section_text:
        if pure_reexport:
            return True, "N/A（纯 re-export 包，无本地函数/类定义）"
        return False, "Python 包目录缺少 ## 关键符号 段"
    rows = _table_rows(section_text, {"符号", "名称"})
    symbol_names: list[str] = []
    issues: list[str] = []

    for row in rows:
        label, _ = _cell_label_and_target(row.cells[0])
        if not label:
            continue
        symbol_names.append(label)

        # AST-level reality verification when source files are present
        if (
            context is not None
            and context.source_dir is not None
            and len(row.cells) >= 3
        ):
            loc = _unwrap_formatting(row.cells[2])
            file_part = loc.split(":")[0].strip()
            if file_part.endswith(".py"):
                if context.virtual_source:
                    if file_part not in (context.source_files or ()):
                        issues.append(f"关键符号定义位置文件 {file_part!r} 在源目录中不存在")
                else:
                    source_file = context.source_dir / file_part
                    if source_file.is_file():
                        ast_symbols = _extract_ast_symbols(source_file)
                        clean_name = label.split("(")[0].strip()
                        root_name = clean_name.split(".")[0].strip()
                        if (
                            ast_symbols
                            and clean_name not in ast_symbols
                            and root_name not in ast_symbols
                        ):
                            issues.append(f"符号 {label!r} 未在 {file_part} 的 AST 定义中找到")
                    else:
                        issues.append(f"关键符号定义位置文件 {file_part!r} 在源目录中不存在")

    if issues:
        return False, "; ".join(issues)
    if len(symbol_names) < 3:
        if pure_reexport:
            return True, f"N/A（纯 re-export 包，已列出 {len(symbol_names)} 个导出符号）"
        return False, f"Python 包关键符号仅 {len(symbol_names)} 个（需 >= 3）"
    return True, f"关键符号 {len(symbol_names)} 个"


def check_7_no_banned_words(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check that vague banned terms are absent."""

    del source_dir, context
    found: list[str] = []
    lines = content.splitlines()
    for word in BANNED_WORDS:
        for line_number, line in enumerate(lines, 1):
            if word in line:
                found.append(f"'{word}' (L{line_number})")
                break
    if found:
        return False, f"发现禁止词: {', '.join(found)}"
    return True, "无禁止词"


def check_8_breadcrumb(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check breadcrumb navigation before the first level-two section."""

    del source_dir, context
    intro = re.split(r"^##[ \t]+", content, maxsplit=1, flags=re.MULTILINE)[0]
    if re.search(r"^\s*\*\*导航\*\*\s*:", intro, re.MULTILINE):
        return True, "面包屑导航存在"
    if re.search(r"^\s*>?\s*面包屑\s*:", intro, re.MULTILINE):
        return True, "面包屑导航存在（兼容旧格式）"
    return False, "缺少文档开头的面包屑导航 (**导航**: ...)"


def _dependency_row_issue(
    row: _TableRow, context: _ValidationContext | None
) -> str | None:
    if len(row.cells) < 3:
        return f"依赖关系表第 {row.line_number} 行列数不足"
    direction = _strip_markdown(row.cells[0])
    if not re.match(r"^(?:⬆|⬇|↔)", direction):
        return f"依赖关系表第 {row.line_number} 行缺少方向标记"
    module = _strip_markdown(row.cells[1])
    relationship = _strip_markdown(row.cells[2])
    empty_values = {"", "-", "—", "无", "N/A", "n/a", "TODO", "待补充"}
    if module in empty_values:
        return f"依赖关系表第 {row.line_number} 行模块名无实质内容"
    if relationship in empty_values or len(relationship) < 6:
        return f"依赖关系表第 {row.line_number} 行关系说明不够具体"

    if context is None:
        if not re.search(r"\[[^\]]+\]\([^)]+\)", row.raw):
            return f"依赖关系表第 {row.line_number} 行缺少 Markdown 文档链接"
        return None

    links = parse_markdown_links(
        row.raw,
        source_doc=context.doc_path,
        docs_root=context.docs_root,
    )
    invalid = [link for link in links if link.disposition is LinkDisposition.INVALID]
    if invalid:
        return f"依赖关系表第 {row.line_number} 行包含不安全链接: {invalid[0].reason}"
    local_links = [
        link for link in links if link.disposition is LinkDisposition.LOCAL_DOCUMENT
    ]
    if len(local_links) != 1:
        return f"依赖关系表第 {row.line_number} 行必须且只能有一个本地文档链接"
    link = local_links[0]
    if link.exists is not True:
        return f"依赖关系表第 {row.line_number} 行链接目标不存在: {link.raw_target}"
    if link.project_relative_path == context.doc_relative:
        return f"依赖关系表第 {row.line_number} 行不能仅链接当前文档"
    return None


def check_9_dependency_table(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check a substantive dependency table and its safe local document links."""

    del source_dir
    profile = context.profile if context is not None else PROFILE_STANDARD
    if profile == PROFILE_PLACEHOLDER:
        return True, "N/A（placeholder 不强制依赖关系表）"
    section_text = _section(content, "依赖关系")
    if not section_text:
        return False, "缺少 ## 依赖关系 段"
    rows = _table_rows(section_text, {"方向"})
    if not rows:
        return False, "依赖关系表为空或不是 Markdown 表格"
    issues = [
        issue
        for row in rows
        if (issue := _dependency_row_issue(row, context)) is not None
    ]
    if issues:
        return False, "; ".join(issues)
    return True, f"依赖关系 {len(rows)} 条，说明及链接均有效"


def _check_rich_section(
    content: str,
    headings: Sequence[str],
    *,
    label: str,
    min_chars: int,
    context: _ValidationContext | None,
) -> tuple[bool, str]:
    """Shared v4.5 rule for the three added standard-profile sections.

    A section either carries substantive prose, or explicitly declares
    ``本节不适用`` together with a concrete reason. Placeholder documents are
    exempt. Missing/empty/filler sections fail as advisory.
    """

    profile = context.profile if context is not None else PROFILE_STANDARD
    if profile == PROFILE_PLACEHOLDER:
        return True, f"placeholder 无需 ## {label} 段"
    section_text = _section_any(content, headings)
    if section_text is None:
        return False, f"缺少 ## {label} 段（或写「本节不适用：<理由>」）"
    stripped = _strip_markdown(section_text)
    if not stripped:
        return False, f"## {label} 段为空"
    if "本节不适用" in stripped:
        reason = stripped.split("本节不适用", 1)[1].strip(" ：:—-・·、,，.。;；\n\t")
        if len(reason) < 6:
            return False, f"## {label} 声明不适用但未给出具体理由"
        return True, f"## {label} 已声明不适用（理由 {len(reason)} 字）"
    if len(stripped) < min_chars:
        return False, f"## {label} 内容过短（{len(stripped)} 字，需 ≥{min_chars}）"
    sentences = _sentence_count(section_text)
    if sentences < 2:
        return False, f"## {label} 需至少 2 句实质说明（当前 {sentences} 句）"
    return True, f"## {label} 内容充实（{len(stripped)} 字 / {sentences} 句）"


def check_10_data_state(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check the ``## 数据与状态`` section added in v4.5."""

    del source_dir
    return _check_rich_section(
        content,
        ("数据与状态", "数据与状态管理"),
        label="数据与状态",
        min_chars=60,
        context=context,
    )


def check_11_perf_resources(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check the ``## 性能与资源特征`` section added in v4.5."""

    del source_dir
    return _check_rich_section(
        content,
        ("性能与资源特征", "性能与资源", "性能特征"),
        label="性能与资源特征",
        min_chars=60,
        context=context,
    )


def check_12_change_migration(
    content: str,
    source_dir: str | os.PathLike[str] | None = None,
    *,
    context: _ValidationContext | None = None,
) -> tuple[bool, str]:
    """Check the ``## 变更与迁移注意`` section added in v4.5."""

    del source_dir
    return _check_rich_section(
        content,
        ("变更与迁移注意", "变更与迁移", "迁移注意"),
        label="变更与迁移注意",
        min_chars=60,
        context=context,
    )


CHECKS = [
    (1, "file_manifest_table", "文件清单表格", check_1_file_table),
    (2, "overview_min_8", "概述 ≥8 句", check_2_overview),
    (3, "system_role", "系统角色段", check_3_system_role),
    (4, "subdir_table", "子目录表", check_4_subdir_table),
    (5, "status_marker", "状态标记", check_5_status),
    (6, "symbol_table", "关键符号表", check_6_symbol_table),
    (7, "no_banned_words", "无禁止词", check_7_no_banned_words),
    (8, "breadcrumb", "面包屑导航", check_8_breadcrumb),
    (9, "dependency_table", "依赖关系表", check_9_dependency_table),
    (10, "data_state", "数据与状态", check_10_data_state),
    (11, "perf_resources", "性能与资源特征", check_11_perf_resources),
    (12, "change_migration", "变更与迁移注意", check_12_change_migration),
]


def _display_path(value: str | os.PathLike[str] | None) -> str | None:
    if value is None:
        return None
    try:
        return os.fspath(value)
    except TypeError:
        return repr(value)


def _not_run_checks(reason: str) -> list[dict[str, Any]]:
    return [
        {
            "id": check_id,
            "name": name,
            "label": label,
            "severity": "critical" if check_id in CRITICAL_CHECK_IDS else "advisory",
            "result": "N/A",
            "detail": f"未执行: {reason}",
        }
        for check_id, name, label, _ in CHECKS
    ]


def _critical_result(
    doc_path: str | os.PathLike[str],
    source_dir: str | os.PathLike[str] | None,
    requested_profile: str,
    *,
    error_code: str,
    message: str,
) -> dict[str, Any]:
    profile = (
        requested_profile
        if requested_profile in {PROFILE_STANDARD, PROFILE_PLACEHOLDER}
        else None
    )
    checks = _not_run_checks(message)
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "file": _display_path(doc_path),
        "source_dir": _display_path(source_dir),
        "requested_profile": requested_profile,
        "profile": profile,
        "checks": checks,
        "passed": 0,
        "failed": 0,
        "na": len(checks),
        "known_issue_count": 0,
        "known_issues": [],
        "advisories": [],
        "critical_failed": 1,
        "critical": True,
        "qualified": False,
        "ok": False,
        "error_code": error_code,
        "error": message,
        "errors": [message],
    }


def _invalid_link_errors(content: str, context: _ValidationContext) -> list[str]:
    errors: list[str] = []
    for link in parse_markdown_links(
        content,
        source_doc=context.doc_path,
        docs_root=context.docs_root,
    ):
        if link.disposition is LinkDisposition.INVALID:
            errors.append(f"不安全 Markdown 链接 {link.raw_target!r}: {link.reason}")
    return sorted(set(errors))


def validate_doc(
    doc_path: str | os.PathLike[str],
    source_dir: str | os.PathLike[str] | None = None,
    *,
    profile: str = PROFILE_AUTO,
    project_docs_dir: str | os.PathLike[str] | None = None,
    project_root: str | os.PathLike[str] | None = None,
    source_inventory: tuple[Sequence[str], Sequence[str]] | None = None,
    project_config: proj_doc_config.ProjectDocConfig | None = None,
) -> dict[str, Any]:
    """Run all checks and always return the same complete result structure."""

    try:
        context, content = _build_context(
            doc_path,
            source_dir,
            profile=profile,
            project_docs_dir=project_docs_dir,
            project_root=project_root,
            source_inventory=source_inventory,
            project_config=project_config,
        )
    except FileNotFoundError:
        return _critical_result(
            doc_path,
            source_dir,
            profile,
            error_code="document-not-found",
            message="file not found",
        )
    except StrictUtf8Error as exc:
        return _critical_result(
            doc_path,
            source_dir,
            profile,
            error_code="invalid-utf8",
            message=str(exc),
        )
    except (OSError, ValueError, ProjectDocsContractError) as exc:
        return _critical_result(
            doc_path,
            source_dir,
            profile,
            error_code="path-or-input-error",
            message=str(exc),
        )

    critical_errors = _invalid_link_errors(content, context)
    advisories = _absolute_path_advisories(content)
    expected_rules = context.project_config.validation.expected_failures
    doc_rel_folded = context.doc_relative.casefold()
    results: list[dict[str, Any]] = []
    known_issues: list[dict[str, Any]] = []
    for check_id, name, label, function in CHECKS:
        try:
            passed, detail = function(content, source_dir, context=context)
        except (
            Exception
        ) as exc:  # A broken check must be reported, never hide the rest.
            passed = False
            detail = f"检查异常: {type(exc).__name__}: {exc}"
        status = (
            "N/A"
            if passed and detail.startswith("N/A")
            else ("PASS" if passed else "FAIL")
        )
        matched_rule = None
        if status == "FAIL" and expected_rules:
            for rule in expected_rules:
                if (
                    rule.path.casefold() == doc_rel_folded
                    and rule.check_id == check_id
                ):
                    matched_rule = rule
                    break
        if matched_rule is not None:
            status = "KNOWN_ISSUE"
            known_issues.append(
                {
                    "path": context.doc_relative,
                    "check_id": check_id,
                    "name": name,
                    "label": label,
                    "detail": detail,
                    "reason": matched_rule.reason,
                    "review_date": matched_rule.review_date,
                }
            )
            detail = f"已知预期失败 ({matched_rule.reason}): {detail}"
        results.append(
            {
                "id": check_id,
                "name": name,
                "label": label,
                "severity": (
                    "critical" if check_id in CRITICAL_CHECK_IDS else "advisory"
                ),
                "result": status,
                "detail": detail,
            }
        )

    passed_count = sum(result["result"] == "PASS" for result in results)
    failed_count = sum(result["result"] == "FAIL" for result in results)
    na_count = sum(result["result"] == "N/A" for result in results)
    known_issue_count = len(known_issues)
    critical_check_failures = sum(
        result["result"] == "FAIL" and result["severity"] == "critical"
        for result in results
    )
    critical_failed = critical_check_failures + len(critical_errors)
    qualified = failed_count == 0 and not critical_errors

    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "file": _display_path(doc_path),
        "source_dir": _display_path(source_dir),
        "requested_profile": profile,
        "profile": context.profile,
        "checks": results,
        "passed": passed_count,
        "failed": failed_count,
        "na": na_count,
        "known_issue_count": known_issue_count,
        "known_issues": known_issues,
        "advisories": advisories,
        "critical_failed": critical_failed,
        "critical": critical_failed > 0,
        "qualified": qualified,
        "ok": qualified,
        "error_code": "unsafe-markdown-link" if critical_errors else None,
        "error": critical_errors[0] if critical_errors else None,
        "errors": critical_errors,
    }


def _audit_single_doc_inventory(
    rel_path: str,
    root: Path,
    docs_root: Path,
    project_config: proj_doc_config.ProjectDocConfig,
) -> dict[str, Any] | None:
    """Compare one document's ``## 文件清单`` entries against direct disk files."""

    pure = PurePosixPath(rel_path)
    if pure.name == "index.md" or pure.name.startswith("_"):
        return None
    src_rel = pure.with_suffix("").as_posix()
    src_dir = root / pure.with_suffix("")
    try:
        src_stat = src_dir.lstat()
    except OSError:
        return None
    if os.path.islink(src_dir) or not os.path.isdir(src_dir):
        return None
    reparse_flag = 0x400
    if bool(getattr(src_stat, "st_file_attributes", 0) & reparse_flag):
        return None
    if proj_doc_config.should_exclude_directory(
        src_dir.name, src_rel, config=project_config
    ):
        return None

    disk_files = sorted(
        entry.name
        for entry in os.scandir(src_dir)
        if not entry.name.startswith(".") and entry.is_file(follow_symlinks=False)
    )
    disk_set = set(disk_files)

    content = read_utf8(docs_root / pure)
    section_text = _section_any(content, ("文件清单",))
    if section_text is not None:
        rows, _issues = _manifest_rows(
            section_text,
            kind="file",
            headers={"文件", "文件名"},
        )
        doc_set = {row.name for row in rows}
    else:
        doc_set = set()

    missing = sorted(disk_set - doc_set)
    extra = sorted(doc_set - disk_set)
    if not missing and not extra:
        return {"audited": True, "issue": None}
    return {
        "audited": True,
        "issue": {
            "doc": rel_path,
            "source_dir": src_rel,
            "disk_count": len(disk_files),
            "doc_count": len(doc_set),
            "missing": missing,
            "extra": extra,
        },
    }


def audit_inventory(
    project_root: str | os.PathLike[str],
    *,
    project_docs_dir: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Audit ``## 文件清单`` of every active project_docs document against disk."""

    root = Path(project_root).resolve(strict=True)
    docs_root = (
        Path(project_docs_dir).resolve(strict=True)
        if project_docs_dir is not None
        else (root / "project_docs").resolve(strict=True)
    )
    project_config = proj_doc_config.load_project_config(root)
    active_paths = discover_active_markdown_paths(docs_root)
    candidates = [
        rel
        for rel in active_paths
        if PurePosixPath(rel).name != "index.md"
        and not PurePosixPath(rel).name.startswith("_")
    ]

    audited_docs = 0
    issues: list[dict[str, Any]] = []
    if candidates:
        max_workers = min(32, (os.cpu_count() or 4) * 4)
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            results = list(
                executor.map(
                    lambda rel: _audit_single_doc_inventory(
                        rel, root, docs_root, project_config
                    ),
                    candidates,
                )
            )
        for item in results:
            if item is None:
                continue
            audited_docs += 1
            if item["issue"] is not None:
                issues.append(item["issue"])

    issues.sort(key=lambda entry: (entry["doc"].casefold(), entry["doc"]))
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "project_root": root.as_posix(),
        "project_docs": docs_root.as_posix(),
        "audited_docs": audited_docs,
        "issue_count": len(issues),
        "ok": len(issues) == 0,
        "issues": issues,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate a project_docs document against its source directory"
    )
    parser.add_argument(
        "doc",
        nargs="?",
        help="Path to the .md document to validate (omit when using --audit-inventory)",
    )
    parser.add_argument(
        "--audit-inventory",
        metavar="PROJECT_ROOT",
        dest="audit_inventory",
        help="Batch-audit ## 文件清单 of all active project_docs against disk in parallel",
    )
    parser.add_argument(
        "--source-dir",
        "--source_dir",
        "-s",
        dest="source_dir",
        help="Corresponding source directory for exact inventory comparison",
    )
    parser.add_argument(
        "--project-docs",
        "--docs-root",
        dest="project_docs",
        help="Trusted project_docs root (otherwise inferred from the document path)",
    )
    parser.add_argument(
        "--project-root",
        help="Trusted project root used to bound the source directory",
    )
    parser.add_argument(
        "--profile",
        choices=PROFILES,
        default=PROFILE_AUTO,
        help="Validation profile (default: auto)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero for advisory as well as critical check failures",
    )
    parser.add_argument("--json", action="store_true", help="Write only JSON to stdout")
    return parser


def _result_exit_code(result: dict[str, Any], *, strict: bool) -> int:
    if result["error_code"] is not None:
        return EXIT_CRITICAL_ERROR
    if result["critical_failed"]:
        return EXIT_VALIDATION_FAILED
    if strict and result["failed"]:
        return EXIT_VALIDATION_FAILED
    return EXIT_OK


def _configure_stdout_utf8() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8", errors="strict")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    _configure_stdout_utf8()

    if args.audit_inventory is not None:
        try:
            report = audit_inventory(
                args.audit_inventory,
                project_docs_dir=args.project_docs,
            )
        except (
            OSError,
            ValueError,
            ProjectDocsContractError,
            proj_doc_config.ConfigError,
        ) as exc:
            error_payload = {
                "schema_version": RESULT_SCHEMA_VERSION,
                "ok": False,
                "error_code": "audit-error",
                "error": str(exc),
                "issues": [],
            }
            if args.json:
                print(stable_json_dumps(error_payload), end="")
            else:
                print(f"ERROR [audit-error]: {exc}", file=sys.stderr)
            return EXIT_CRITICAL_ERROR

        if args.json:
            print(stable_json_dumps(report), end="")
        elif report["ok"]:
            print(
                f"所有 {report['audited_docs']} 份文档文件清单与磁盘一致 ✅"
            )
        else:
            print(
                f"审计 {report['audited_docs']} 份文档，发现 {report['issue_count']} 份存在文件清单差异:"
            )
            for issue in report["issues"]:
                print(
                    f"  {issue['doc']}: 磁盘 {issue['disk_count']} / 文档 {issue['doc_count']}"
                )
                if issue["missing"]:
                    print(f"    漏文件: {issue['missing']}")
                if issue["extra"]:
                    print(f"    幽灵条目: {issue['extra']}")
        return EXIT_OK if report["ok"] else EXIT_VALIDATION_FAILED

    if not args.doc:
        parser.error("the following arguments are required: doc")

    result = validate_doc(
        args.doc,
        args.source_dir,
        profile=args.profile,
        project_docs_dir=args.project_docs,
        project_root=args.project_root,
    )
    exit_code = _result_exit_code(result, strict=args.strict)

    if args.json:
        print(stable_json_dumps(result), end="")
        return exit_code

    print(f"=== {result['file']} ===")
    if result["error"]:
        print(f"ERROR [{result['error_code']}]: {result['error']}", file=sys.stderr)
    for check in result["checks"]:
        icon = {"PASS": "✅", "FAIL": "❌", "N/A": "⬜"}[check["result"]]
        print(f"  {icon} #{check['id']} {check['label']}: {check['detail']}")
    print("  ---")
    print(
        f"  PASS: {result['passed']}  FAIL: {result['failed']}  "
        f"N/A: {result['na']}  CRITICAL: {result['critical_failed']}"
    )
    print(f"  Profile: {result['profile']}  Qualified: {result['qualified']}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
