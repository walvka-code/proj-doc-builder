# Changelog

All notable changes to this project are recorded here. The skill version
(`SKILL.md` frontmatter), the manifest producer version and the package version
move together.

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
