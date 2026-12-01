# 批量生成指南（Batch Generation）

当项目规模较大（例如数百至数千个源码目录）且处于首次从零生成或大范围重构阶段时，逐目录人工交互式生成文档耗时过长。此时可采用“脚手架导出 → 外部脚本批量生成 → 校验闭环 → 抽样人工复核”的受控路径。

## 1. 四步零到全量流程

```powershell
# 1. 初始化 project_docs/ 与 .projdoc.toml 骨架（已有项目可用 --suggest-excludes 查看建议）
python "<skill-dir>/tools/pipeline/sync_project_docs.py" . --init

# 2. 查看紧凑概览与边界/跳过分布，并导出校验器同口径脚手架
python "<skill-dir>/tools/pipeline/sync_project_docs.py" . --dry-run --summary
python "<skill-dir>/tools/pipeline/sync_project_docs.py" . --dry-run --scaffold-dump work_scaffold.json --summary --json
# 若只需针对少数目录导出脚手架，可加 --paths src/a,src/b

# 3. 使用内置参考生成器批量生成（默认跳过已存在文档，加 --overwrite 才覆盖）
python "<skill-dir>/tools/pipeline/gen_docs_from_scaffold.py" --scaffold work_scaffold.json --project-root .

# 4. 校验闭环后原子发布（发布时自动在 project_docs/.quarantine/backup-<gen>/ 留存回滚快照）
python "<skill-dir>/tools/pipeline/sync_project_docs.py" . --apply
```

单文档定向修复可直接使用：

```powershell
python "<skill-dir>/tools/pipeline/sync_project_docs.py" . --regenerate src/module
```

误覆盖或需要回退最近一次 `--apply` 时可使用：

```powershell
python "<skill-dir>/tools/pipeline/sync_project_docs.py" . --restore --dry-run
python "<skill-dir>/tools/pipeline/sync_project_docs.py" . --restore
```

`work_scaffold.json` 中每个目录条目都已按**校验器同口径**给出：

- `recommended_profile`（`standard` 或 `placeholder`）及 `profile_basis`；
- `inventory_files` 与 `inventory_subdirs`（已排除 `.` 开头隐藏项、根 `CLAUDE.md` 与 `.projdoc.toml` 排除目录）；
- `is_boundary`（boundary 目录的 `check_4` 自动判 N/A）；
- `precomputed_links`（`parent`、`children`、`tests` 的合法相对链接）；
- `direct_files[].facts`（仅 `--scaffold-dump` 导出时填充）：每个直接文件的 `kind`（`python` / `config` / `markdown` / `text` / `binary`）、`lines`，以及按类型给出的 `symbols`（Python 顶层类/函数/常量）、`keys`（YAML/TOML/JSON/CSV 顶层键）、`headings`（Markdown 前几级标题）、`first_line`（文本首行）。

`facts` 的意义：文件清单的「用途」与「关键内容」两列可以直接由事实填充，不必让生成器重新打开每个文件、重新实现 Python AST / 配置键 / Markdown 标题提取 —— 这是自研生成器通常需要好几轮修正才能通过校验的主要原因。约定：**没有 `facts` 的条目按 `kind` 只写文件类型，不要凭文件名猜内容**。

## 2. 批量生成的质量底线

1. **严格使用校验器口径清单**：文件清单表与子目录表以 `inventory_files` / `inventory_subdirs` 为准，避免引入隐藏文件或被排除目录。
2. **禁止模板套话与跨文档复制粘贴**：系统角色段应引用本目录真实文件名/符号名（反引号包裹），不要对所有目录填充千篇一律的空泛话术。
3. **仅处理 `scan.worklist` 范围**：批量脚本不得覆盖已有且未变化的优质历史文档，除非用户明确要求全量重建。
4. **必须走完质量闸门**：
   - `python "<skill-dir>/tools/pipeline/sync_project_docs.py" . --dry-run --summary --json` 查看 `validation.by_check` 与 `audit_failure_count`；
   - `python "<skill-dir>/tools/validate/validate_doc.py" --audit-inventory . --json` 确认 0 漏文件 / 0 幽灵条目；
   - 首轮（`first_run == true`）无 strict 阻断，必须由调用方主动把 `audit_failure_count` 压低至 0（或通过 `[validation.expected_failures]` 显式登记已知例外）。
5. **抽样人工复核**：批量生成完成后，按顶层模块分层抽检至少 5–10 份核心目录文档，确认架构描述与关键符号准确无误，再执行 `--apply`。
