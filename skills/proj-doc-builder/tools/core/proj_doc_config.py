# -*- coding: utf-8 -*-
"""Unified project-level configuration loader for ``proj-doc-builder``.

Reads optional ``.projdoc.toml`` from the project root using Python 3.12+
standard library ``tomllib``.  When absent, all settings fall back to safe,
backward-compatible defaults so existing repositories and tests behave
identically out of the box.
"""

from __future__ import annotations

import fnmatch
import os
import stat
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

CONFIG_FILENAME = ".projdoc.toml"

DEFAULT_EXCLUDE_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".svn",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        "node_modules",
        ".lingma",
        ".deepseek",
        ".vscode",
        ".idea",
        ".settings",
        ".dsh",
        "Debug",
        "test_reports",
        "_extract",
        "target",
        "project_docs",
        "sub_plan",
        ".hypothesis",
    }
)

DEFAULT_MAX_DEPTH = 8
DEFAULT_CLAUDE_MAX_BYTES = 24_576
DEFAULT_CLAUDE_MAX_DEPTH = 0
DEFAULT_CLAUDE_COLLAPSE_THRESHOLD = 20
DEFAULT_PUBLISH_MAX_HISTORY = 10


class ConfigError(ValueError):
    """Raised when ``.projdoc.toml`` is malformed, unsafe, or invalid."""


def is_placeholder_directory(
    files: Sequence[str], subdirs: Sequence[str]
) -> bool:
    """Canonical placeholder directory predicate shared by scanner and validator.

    A directory is a placeholder iff it has no non-excluded subdirectories and
    its visible files are empty or solely ``__init__.py``.
    """

    if subdirs:
        return False
    return {name.casefold() for name in files}.issubset({"__init__.py"})


@dataclass(frozen=True)
class ExpectedFailureRule:
    """Known expected validation failure exempted from ``audit_failures``."""

    path: str
    check_id: int
    reason: str
    review_date: str = ""


@dataclass(frozen=True)
class ValidationConfig:
    """Validation customization and known-issue allowlist settings."""

    architecture_terms: tuple[str, ...] = ()
    relation_terms: tuple[str, ...] = ()
    extra_architecture_terms: tuple[str, ...] = ()
    extra_relation_terms: tuple[str, ...] = ()
    expected_failures: tuple[ExpectedFailureRule, ...] = ()


@dataclass(frozen=True)
class ScanConfig:
    """Scanner exclusion, depth, and caching settings."""

    max_depth: int = DEFAULT_MAX_DEPTH
    exclude_names: frozenset[str] = DEFAULT_EXCLUDE_NAMES
    exclude_paths: tuple[str, ...] = ()
    use_mtime_cache: bool = False
    exclude_names_folded: frozenset[str] = field(init=False)
    exclude_paths_folded: tuple[str, ...] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "exclude_names_folded",
            frozenset(name.casefold() for name in self.exclude_names),
        )
        object.__setattr__(
            self,
            "exclude_paths_folded",
            tuple(path.casefold() for path in self.exclude_paths),
        )


@dataclass(frozen=True)
class ClaudeIndexConfig:
    """Budget and folding settings for the root ``CLAUDE.md`` document tree."""

    max_bytes: int = DEFAULT_CLAUDE_MAX_BYTES
    max_depth: int = DEFAULT_CLAUDE_MAX_DEPTH
    collapse_threshold: int = DEFAULT_CLAUDE_COLLAPSE_THRESHOLD


@dataclass(frozen=True)
class PublishConfig:
    """Coordinator publish retention settings."""

    max_history_entries: int = DEFAULT_PUBLISH_MAX_HISTORY


@dataclass(frozen=True)
class ProjectDocConfig:
    """Complete resolved configuration for a project root."""

    scan: ScanConfig = field(default_factory=ScanConfig)
    claude_index: ClaudeIndexConfig = field(default_factory=ClaudeIndexConfig)
    publish: PublishConfig = field(default_factory=PublishConfig)
    validation: ValidationConfig = field(default_factory=ValidationConfig)
    strict_config: bool = False
    warnings: tuple[str, ...] = ()
    config_path: str | None = None


DEFAULT_CONFIG = ProjectDocConfig()


def _is_reparse(stat_result: os.stat_result) -> bool:
    attributes = getattr(stat_result, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _normalize_exclude_path(raw: str) -> str:
    value = raw.strip().replace("\\", "/").strip("/")
    if not value or "\0" in value or ".." in value.split("/"):
        raise ConfigError(f"invalid exclude_paths pattern: {raw!r}")
    return value


def _require_non_negative_int(
    table: Mapping[str, Any], key: str, default: int, *, minimum: int = 0
) -> int:
    if key not in table:
        return default
    value = table[key]
    if type(value) is not int or value < minimum:
        raise ConfigError(f"{key} must be an integer >= {minimum}, got {value!r}")
    return value


def _require_bool(table: Mapping[str, Any], key: str, default: bool) -> bool:
    if key not in table:
        return default
    value = table[key]
    if type(value) is not bool:
        raise ConfigError(f"{key} must be a boolean, got {value!r}")
    return value


def _require_string_list(table: Mapping[str, Any], key: str) -> tuple[str, ...]:
    if key not in table:
        return ()
    value = table[key]
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ConfigError(f"{key} must be an array of strings")
    return tuple(item.strip() for item in value if item.strip())


def _handle_unknown_keys(
    label: str,
    unknown: set[str],
    *,
    strict: bool,
    warnings: list[str],
) -> None:
    if not unknown:
        return
    message = f"unknown {label}: {sorted(unknown)}"
    if strict:
        raise ConfigError(message)
    warnings.append(message)


def _parse_expected_failures(raw: Any) -> tuple[ExpectedFailureRule, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ConfigError(
            "[validation].expected_failures must be an array of tables"
        )
    rules: list[ExpectedFailureRule] = []
    for index, item in enumerate(raw):
        if not isinstance(item, Mapping):
            raise ConfigError(
                f"validation.expected_failures[{index}] must be a table"
            )
        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ConfigError(
                f"validation.expected_failures[{index}].path must be a non-empty string"
            )
        norm_path = raw_path.strip().replace("\\", "/").strip("/")
        if not norm_path or "\0" in norm_path or ".." in norm_path.split("/"):
            raise ConfigError(
                f"validation.expected_failures[{index}].path is invalid: {raw_path!r}"
            )
        check_id = item.get("check_id")
        if type(check_id) is not int or not (1 <= check_id <= 12):
            raise ConfigError(
                f"validation.expected_failures[{index}].check_id must be an integer 1..12"
            )
        reason = item.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ConfigError(
                f"validation.expected_failures[{index}].reason must be a non-empty string"
            )
        review_date = item.get("review_date", "")
        if not isinstance(review_date, str):
            raise ConfigError(
                f"validation.expected_failures[{index}].review_date must be a string"
            )
        rules.append(
            ExpectedFailureRule(
                path=norm_path,
                check_id=check_id,
                reason=reason.strip(),
                review_date=review_date.strip(),
            )
        )
    return tuple(rules)


def parse_config_dict(
    data: Mapping[str, Any], *, config_path: str | None = None
) -> ProjectDocConfig:
    """Validate and build a :class:`ProjectDocConfig` from parsed TOML data."""

    strict_config = _require_bool(data, "strict_config", False)
    warnings: list[str] = []

    allowed_top = {"strict_config", "scan", "claude_index", "publish", "validation"}
    _handle_unknown_keys(
        "top-level config section(s)",
        set(data) - allowed_top,
        strict=strict_config,
        warnings=warnings,
    )

    raw_scan = data.get("scan", {})
    if not isinstance(raw_scan, Mapping):
        raise ConfigError("[scan] must be a table")
    _handle_unknown_keys(
        "[scan] key(s)",
        set(raw_scan)
        - {
            "max_depth",
            "exclude_names",
            "exclude_paths",
            "use_mtime_cache",
        },
        strict=strict_config,
        warnings=warnings,
    )
    extra_names = _require_string_list(raw_scan, "exclude_names")
    raw_paths = _require_string_list(raw_scan, "exclude_paths")
    exclude_paths = tuple(_normalize_exclude_path(item) for item in raw_paths)
    scan_cfg = ScanConfig(
        max_depth=_require_non_negative_int(
            raw_scan, "max_depth", DEFAULT_MAX_DEPTH, minimum=1
        ),
        exclude_names=DEFAULT_EXCLUDE_NAMES | frozenset(extra_names),
        exclude_paths=exclude_paths,
        use_mtime_cache=_require_bool(raw_scan, "use_mtime_cache", False),
    )

    raw_claude = data.get("claude_index", {})
    if not isinstance(raw_claude, Mapping):
        raise ConfigError("[claude_index] must be a table")
    _handle_unknown_keys(
        "[claude_index] key(s)",
        set(raw_claude)
        - {
            "max_bytes",
            "max_depth",
            "collapse_threshold",
        },
        strict=strict_config,
        warnings=warnings,
    )
    claude_cfg = ClaudeIndexConfig(
        max_bytes=_require_non_negative_int(
            raw_claude, "max_bytes", DEFAULT_CLAUDE_MAX_BYTES, minimum=0
        ),
        max_depth=_require_non_negative_int(
            raw_claude, "max_depth", DEFAULT_CLAUDE_MAX_DEPTH, minimum=0
        ),
        collapse_threshold=_require_non_negative_int(
            raw_claude,
            "collapse_threshold",
            DEFAULT_CLAUDE_COLLAPSE_THRESHOLD,
            minimum=2,
        ),
    )

    raw_publish = data.get("publish", {})
    if not isinstance(raw_publish, Mapping):
        raise ConfigError("[publish] must be a table")
    _handle_unknown_keys(
        "[publish] key(s)",
        set(raw_publish) - {"max_history_entries"},
        strict=strict_config,
        warnings=warnings,
    )
    publish_cfg = PublishConfig(
        max_history_entries=_require_non_negative_int(
            raw_publish,
            "max_history_entries",
            DEFAULT_PUBLISH_MAX_HISTORY,
            minimum=0,
        )
    )

    raw_validation = data.get("validation", {})
    if not isinstance(raw_validation, Mapping):
        raise ConfigError("[validation] must be a table")
    _handle_unknown_keys(
        "[validation] key(s)",
        set(raw_validation)
        - {
            "architecture_terms",
            "relation_terms",
            "extra_architecture_terms",
            "extra_relation_terms",
            "expected_failures",
        },
        strict=strict_config,
        warnings=warnings,
    )
    validation_cfg = ValidationConfig(
        architecture_terms=_require_string_list(raw_validation, "architecture_terms"),
        relation_terms=_require_string_list(raw_validation, "relation_terms"),
        extra_architecture_terms=_require_string_list(
            raw_validation, "extra_architecture_terms"
        ),
        extra_relation_terms=_require_string_list(
            raw_validation, "extra_relation_terms"
        ),
        expected_failures=_parse_expected_failures(
            raw_validation.get("expected_failures")
        ),
    )

    return ProjectDocConfig(
        scan=scan_cfg,
        claude_index=claude_cfg,
        publish=publish_cfg,
        validation=validation_cfg,
        strict_config=strict_config,
        warnings=tuple(warnings),
        config_path=config_path,
    )


def load_project_config(project_root: str | os.PathLike[str] | None) -> ProjectDocConfig:
    """Load optional ``.projdoc.toml`` from ``project_root``; fail closed if invalid."""

    if project_root is None:
        return DEFAULT_CONFIG
    root = Path(project_root)
    config_file = root / CONFIG_FILENAME
    try:
        info = config_file.lstat()
    except FileNotFoundError:
        return DEFAULT_CONFIG
    except OSError as exc:
        raise ConfigError(f"cannot inspect {CONFIG_FILENAME}: {exc}") from exc

    if config_file.is_symlink() or _is_reparse(info):
        raise ConfigError(f"{CONFIG_FILENAME} must not be a symlink or reparse point")
    if not stat.S_ISREG(info.st_mode):
        raise ConfigError(f"{CONFIG_FILENAME} must be a regular file")

    try:
        resolved_root = root.resolve(strict=True)
        resolved_config = config_file.resolve(strict=True)
        resolved_config.relative_to(resolved_root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ConfigError(f"{CONFIG_FILENAME} resolves outside project root") from exc

    try:
        raw_bytes = config_file.read_bytes()
        text = raw_bytes.decode("utf-8", errors="strict")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{CONFIG_FILENAME} must be strict UTF-8: {exc}") from exc

    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{CONFIG_FILENAME} TOML parse error: {exc}") from exc
    if not isinstance(parsed, Mapping):
        raise ConfigError(f"{CONFIG_FILENAME} root must be a table")
    return parse_config_dict(parsed, config_path=CONFIG_FILENAME)


def should_exclude_directory(
    name: str,
    relative_path: str = "",
    *,
    config: ProjectDocConfig | ScanConfig | None = None,
    extra_exclude_names: Sequence[str] | frozenset[str] = (),
) -> bool:
    """Return whether a directory should be pruned from source scanning."""

    scan_cfg = (
        config.scan
        if isinstance(config, ProjectDocConfig)
        else config if isinstance(config, ScanConfig) else DEFAULT_CONFIG.scan
    )
    folded_name = name.casefold()
    if name.startswith(".") or folded_name in scan_cfg.exclude_names_folded:
        return True
    if extra_exclude_names and folded_name in {
        item.casefold() for item in extra_exclude_names
    }:
        return True

    if relative_path and scan_cfg.exclude_paths_folded:
        norm_rel = relative_path.replace("\\", "/").strip("/").casefold()
        for pattern in scan_cfg.exclude_paths_folded:
            if pattern.startswith("**/"):
                tail = pattern[3:]
                if norm_rel == tail or norm_rel.endswith("/" + tail) or fnmatch.fnmatchcase(norm_rel, pattern):
                    return True
            if norm_rel == pattern or norm_rel.startswith(pattern + "/"):
                return True
            if any(ch in pattern for ch in "*?[") and fnmatch.fnmatchcase(norm_rel, pattern):
                return True
    return False
