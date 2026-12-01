# Changelog

All notable changes to this project are recorded here. The skill version
(`SKILL.md` frontmatter), the manifest producer version and the package version
move together.

## 4.5.2 — 2026-12-01

Closure for the review loop's failure mode: "I read the code again and found
nothing new" only proves the *same* blind spots did not surface a new defect.
This release makes the loop's oracles mechanical instead of authorial.

### Fixed

- **`--full` did not block anything.** It cleared `comparison_previous`, so
  `_strict_document_paths()` returned an empty set and the documented
  "发布前的终审档位" validated every document purely advisorily. With a committed
  v2 baseline present, `--full` now blocks any critical check failure on any
  document (`strict_scope = "full-critical"`); advisory richness checks
  (10/11/12, overview length) stay advisory so an in-progress migration is not
  deadlocked. `expected_failures` whitelists are still honoured under `--full`.
- **`--full` reported a false "本轮为首轮同步".** `first_run` was derived from
  the candidate baseline, which `--full` deliberately clears, so every `--full`
  run of an established project told the user to "use `--full`" while already
  using it. It is now derived from the real committed scan state.
- **Relocated-project error named no remedy.** A clone/move/rename failed with
  a bare "belongs to a different project root". The message now states the two
  fixes: `--full --apply` to rebind, or delete `project_docs/_scan_state.json`
  and re-run as first-run.
- **Atomic write destroyed POSIX file permissions.** `tempfile.mkstemp` creates
  the temp file mode 0600; `os.replace` then atomically swapped it onto a 0644
  destination without restoring the mode, so every sync silently changed
  docs/manifest/CLAUDE.md to 0600 — unreadable by other users in a shared repo
  and 403 on web-served `project_docs/`. The destination's mode is now restored
  on the temp file before the replace (new files use `0o666 & ~umask`). Windows
  is unaffected (chmod there only toggles the read-only bit).

### Added

- **README test-count consistency gate.** `scripts/sync-test-counts.mjs`
  derives the count from `pytest --collect-only` and fails CI on drift
  (`npm run check:counts`). The "Windows: X passed / Y skipped" split is checked
  for arithmetic (`X + Y == total`) rather than re-derived, since it is
  platform-specific. The count drifted on every test-file addition and was
  fixed by hand three times; it is now a machine gate.
- **Claims traceability registry.** `tests/claims.json` +
  `tests/test_claims_registry.py` pin every hard guarantee in `SKILL.md` to a
  named, live test function. Editing the documented sentence without updating
  the registry fails CI; renaming the pinning test without updating the
  registry fails CI. This is the structural answer to "doc says X, code does
  not-X" defects (the loop found four: `--full`, `--init`, phase4 facade,
  contract version).
- **End-to-end fresh-project happy-path test.**
  `tests/test_e2e_fresh_project.py` runs the documented
  `init → scaffold-dump → gen → apply → load --mode brief` chain through real
  CLI subprocesses on a throwaway tree, asserts a non-zero manifest and a
  loadable brief, a zero-change re-apply writes nothing, and `--full` blocks a
  critical failure on an unchanged doc. The `--init` and "文档: 0" defects
  survived 400+ focused unit tests because no test ran the documented happy
  path from scratch.

### Changed

- Suite size is now **469 cases** (Windows: 461 passed / 8 skipped). On Linux
  the six Windows-handle-semantics tests flip to skipped and the two POSIX
  file-permission tests run instead; the total stays 469.

### Compatibility

No format change: `doc_contract_version` stays `4.2`, `GENERATOR_VERSION` stays
`4.5`, `MANIFEST_SCHEMA_VERSION` stays `2`. A project synced under 4.5.0/4.5.1
needs no migration.

## 4.5.1 — 2026-12-01

Review-driven fixes to defects that shipped in 4.5.0. No format change: the manifest
schema, `doc_contract_version` (`4.2`) and every documented flag stay the same, so a
project synced under 4.5.0 needs no migration.

### Fixed

- **`--init` left the project unusable.** It created `project_docs/` and
  `.projdoc.toml` but not the root `CLAUDE.md`, so the very next `--dry-run` died with
  `root CLAUDE.md cannot be resolved`. `--init` now writes a six-block marker skeleton
  (section names taken from `claude_doc_index.REQUIRED_SECTIONS`, so they cannot drift
  from the index writer) and reports `CLAUDE.md: 已生成骨架`. An existing `CLAUDE.md`
  is never touched.
- **`本节不适用`理由被按字母裁剪.** The not-applicable reason stripper in
  `validate_doc.py` held `\\n`/`\\t` as two literal backslashes, so the strip set was
  the letters `n`/`t` instead of whitespace: a reason such as `nnnnnn` was reported as
  missing. Whitespace is stripped now; 12 unit tests cover the escape and the
  declaration forms.
- **`load_docs.py` reported a contract version that never exists.**
  `doc_contract_version` lives on each `files[]` entry, not at manifest top level, so
  both `--mode brief` and `--mode overview` printed `contract: None`. Both modes now
  aggregate the per-document values (`doc_contract_version` = newest,
  `doc_contract_versions` = full list).
- **`check_5` error text hard-coded three status icons** while five are valid;
  the message now lists `STATUS_ICONS` itself (including `📦` and `❓`).
- **The npm tarball shipped `__pycache__/*.pyc`** (44 files, 3.6 MB of a 5 MB
  package; `npm` ignores `.npmignore` when `files` is present, so the exclusion lives
  in `files` and `scripts/check-bundle.mjs` now fails if a byte-code cache is packed).
- **`tools/phase4` was on `sys.path`**, which exposed `engine`, `journal`,
  `cas_storage` and `platform_handles` as top-level modules. `tools/_paths.py` now adds
  only the real subpackage dirs; `import phase4` still resolves through the tools root.
- **The `phase4` facade bound private names through `getattr(_core, name, None)`**, so a
  rename in `phase4_exit.py` would have silently turned `--recover`, journaling and
  fsync into `None` no-ops instead of failing. Every alias is now a direct attribute
  access with an import-time `assert hasattr(...)` guard naming the missing symbols.
- **`expected_failures` check_id was capped at 9** in `.projdoc.toml`, so a project
  could not whitelist a known issue on the v4.5 advisory checks 10/11/12. The cap is
  now `1..12`, matching the real `CHECKS` table.
- `check-bundle.mjs` no longer passes `shell: true` to `execFile` (removes the Node
  DEP0190 warning on Windows) and reports the real tarball size: 51 files, ~1.4 MB.

### Changed

- `README.md` / `README.zh-CN.md` now state the real suite size (436 cases,
  430 passed / 6 skipped on Windows) and `SKILL.md` documents `--init` creating the
  `CLAUDE.md` skeleton, `validation.by_check` covering checks 1–12, and the
  `tools/<subpackage>/` path convention.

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
