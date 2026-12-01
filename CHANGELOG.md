# Changelog

All notable changes to this project are recorded here. The skill version
(`SKILL.md` frontmatter), the manifest producer version and the package version
move together.

## 4.5.0 — 2026-12-01

Three changes to how much a document says, how fast a fresh conversation can read the
project, and where the files live. The skill version (`SKILL.md`), the manifest
producer version and the package version move together; `doc_contract_version` moves
`4.1` → `4.2` because the required document shape changed.

### Added

- **Three new required sections** in the standard document template:
  `## 数据与状态` (persisted files, formats, ownership, lifecycle),
  `## 性能与资源特征` (measured or bounded cost, scale assumptions, what degrades), and
  `## 变更与迁移注意` (what a future reader must know before changing the unit).
  Each accepts an explicit `本节不适用：<≥6 字理由>` escape instead of a hollow
  paragraph. Enforced by new checks 10–12 in `validate_doc.py` (advisory severity, so
  an audit of untouched documents warns instead of blocking).
- **`load_docs.py --mode brief`**: a new default-ish orientation mode that verifies the
  manifest, then returns the project abstract, the top-level subsystems with a one-line
  role for each, and every remaining document condensed to `--summary-chars`
  (default 240) within a `--max-chars` budget (default 16000). Omissions are reported
  as `omitted.documents` with the budget that caused them, and `hints` names the
  drill-down commands. This is the "open a new conversation and understand the project
  in one call" path; `overview` and `target` are unchanged.
- **`tools/_paths.py`** and a uniform bootstrap block: every CLI script now installs the
  tool subpackage directories on `sys.path` before importing siblings, so the flat
  `import scan_dirs` style keeps working from any cwd.

### Changed

- **`tools/` is split into responsibility subpackages**: `core/` (contract, config, link
  math, CLAUDE index), `scan/` (directory scan, link check, marker normalization),
  `validate/` (`validate_doc.py`), `pipeline/` (sync coordinator, scaffold generator),
  `reader/` (`load_docs.py`), plus the existing `phase4/`. `phase4_exit.py` stays at the
  `tools/` root as the Phase 4 CLI entry. Every documented command path, the bundle
  check and the READMEs follow the new layout.
- **`概述` threshold raised from 3–4 sentences to 8–10** (failing below 8), with an
  explicit angle list (定位 / 输入 / 核心处理 / 输出 / 边界 / 失败模式) and a
  four-entity floor. `gen_docs_from_scaffold.py` emits the fuller overview and the three
  new sections instead of leaving them to the writer.
- **Boilerplate blacklist extended** with five more hollow phrases
  (性能良好 / 性能优异 / 高可靠性与高可用性 / 提供必要的支撑功能 /
  相关数据与状态管理 / 相关性能与资源特征).
- **READMEs** gained a real repository-layout tree, including the `tools/` subpackages
  and the `assets/` + `icon.svg` split.

### Compatibility

- `doc_contract_version` is now `4.2`. A manifest carrying `4.1` still loads; run
  `--upgrade-plan` to see what the move requires, then `--migrate-manifest`.
- Existing documents that satisfy 4.1 keep working unchanged: the new checks and the
  higher sentence floor are advisory for untouched files, and strict only for documents
  the current run actually rewrites. Regenerating a document raises it to 4.2 shape.
- `tools/*.py` paths in the docs are now `tools/<subpackage>/*.py`. There is no
  compatibility shim: any external script that hardcodes `tools/sync_project_docs.py`
  or `tools/load_docs.py` must use `tools/pipeline/` or `tools/reader/`.

## 4.4.0 — 2026-11-30

One release for the whole 4.1–4.4 line: scanner and content optimizations, the
apply/backup/restore cycle, incremental validation, the scaffold generator, and lock
domain retention. The skill, producer and package versions move together again.

### Added

- **`gen_docs_from_scaffold.py`** (`tools/`): reference batch generator that consumes
  the `--scaffold-dump` JSON, closing the `init → --scaffold-dump → gen → --apply`
  loop. Each `direct_files[]` entry carries `facts` (`kind` / `lines` / `symbols` /
  `keys` / `headings` / `first_line`) so the writer does not have to guess content
  from a filename.
- **`--scaffold-dump [FILE]`, `--paths`, `--regenerate`** on `sync_project_docs.py`:
  export the scanner's per-file facts, scope a run to explicit paths, and rebuild a
  single document without a full reconcile.
- **`--restore [GENERATION_ID]`**: every successful `--apply` leaves
  `project_docs/.quarantine/backup-<generation>/`; `--restore` rolls the tree back.
  Retention is capped by `[publish] max_history_entries` (default 10).
- **`--suggest-excludes`**: proposes `.projdoc.toml` exclusions for an existing
  project instead of asking the user to start from a blank config.
- **`--prune-locks` and lock-domain retention (4.4)**: unheld `.lock` files older than
  `stale_lock_hours` (default 1h) are removed; `.publish-history-*` keeps the newest
  `history_keep` (default 20) entries per digest; journal and artifacts age out after
  `max_age_hours` (default 168h) so `--recover` still has a window. Runs automatically
  after `--apply` as housekeeping and never blocks a publish.
- **`--migrate-manifest`** (and `--migrate-manifest --dry-run`): produce an upgrade
  plan for `doc_contract_version` and optionally rewrite the manifest.
- **`.projdoc.toml` configuration** (`tools/proj_doc_config.py`): `strict_config`,
  `[scan] use_mtime_cache`, `[publish] max_history_entries`, `[claude_index]`,
  `[validation]`.
- **`init` heuristics** with placeholder-directory alignment and a scaffold inventory,
  plus CLAUDE document-tree index folding.
- **`--summary` and `--diff`**: compact first-run and change reports; `--summary`
  exposes skipped/boundary counts, `--full` exposes `changes_note`.
- **Expected-failure whitelists** aggregate per check (`by_check`) rather than as a
  flat list.

### Changed

- **Content-only directory fingerprints (4.3)**: the scan state hashes content and
  ignores mtime, so touching a file no longer marks its directory changed.
  `change_attribution` names the added/removed/modified files behind each drift, and an
  unstable scan names the directories that kept drifting.
- **Incremental validation (4.3)**: only the directories whose fingerprints moved are
  revalidated.
- **Contract version inheritance (4.2)**: `--apply` keeps the old
  `doc_contract_version` for a document whose sha256 did not change instead of stamping
  the current one.
- **Validator alignment (4.1)**: AST symbol extraction excludes function locals and
  includes re-exports; a pure re-export `__init__` passes check 6; boundary directories
  skip check 4; check 3 accepts configurable terms and banned words; sentence counting
  ignores `e.g.`, version strings (`v3.20.0`) and identifiers; absolute paths in a
  document body produce an advisory, while URLs are not flagged.
- **Status icons**: 📦 (archive) and ❓ (unknown) are part of the status legend (4.2)
  and are written into the templates (4.4).
- **Root-directory wording (4.4)**: the root is no longer described as the "Python
  script directory"; its role text matches what the scanner actually does.
- `.projdoc.toml` unknown keys warn by default and fail only under `strict_config`.

### Compatibility

- Legacy two-argument `scan_dirs.py` calls still work; `scanner_version` is part of the
  scan state and a doc hash cache skips re-reading unchanged files.

## 4.0.0 — 2026-11-05

The project is renamed from `sync-project-docs` to **proj_doc_builder**, and the
bundle now lives at the repository root instead of `packages/sync-project-docs/`.

### Breaking

- **Skill name**: `sync-project-docs` → `proj-doc-builder`. A project-level copy
  under `.dsh/skills/sync-project-docs/` is no longer shadowing this bundle; move
  or delete it.
- **Scan state**: the identity strings written into `project_docs/_scan_state.json`
  changed with the name (`kind`, producer, hash domains). A file written by 3.x is
  rejected with a scan-state error — delete it and run one full scan to re-baseline.
  Documents themselves are untouched; only the baseline is rebuilt.
- **Producer**: new documents are stamped `by proj-doc-builder v4.0`. Markers
  written by 3.x still parse (only the timestamp is read), so old documents need no
  rewrite.

### Changed

- Package name: `@walvka-code/sync-project-docs` → `@walvka-code/proj-doc-builder`.
- Repository renamed: `walvka-code/sync-project-docs` → `walvka-code/proj-doc-builder`.
  The old GitHub URLs redirect; the old Pages address
  (`https://walvka-code.github.io/sync-project-docs/`) no longer serves the index.
- Repository layout: `package.json`, `cordis.patch.yml`, `index.js`, `locale/`,
  `skills/` and `scripts/` sit at the root, so `dsh.bundle` is declared by the root
  manifest. The market index drops its `source.path`.
- Market index: `https://walvka-code.github.io/proj-doc-builder/index.json`.

### Added

- `CHANGELOG.md`.
- `node:test` coverage for the bundled provider (`test/index.test.mjs`).
- `scripts/release.mjs`: repoints `index.json` at the current package commit,
  commits, pushes and prints the install spec.
- `assets/icon-180.png` for the awesome-dsh-plugin storefront tile.

## 3.2.0 — 2026-11-04

First public release, published as `sync-project-docs`: scan a repository, write
one Markdown outline per source directory, publish a hash manifest and CLAUDE
document tree, and serve the result through a verify-then-load reader.
