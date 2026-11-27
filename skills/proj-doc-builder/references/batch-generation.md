# 批量生成指南（Batch Generation）

当项目规模较大（例如数百至数千个源码目录）且处于首次从零生成或大范围重构阶段时，逐目录人工交互式生成文档耗时过长。此时可采用“脚手架导出 → 外部脚本批量生成 → 校验闭环 → 抽样人工复核”的受控路径。

## 1. 导出独立脚手架

```powershell
python "<skill-dir>/tools/sync_project_docs.py" . --init
python "<skill-dir>/tools/sync_project_docs.py" . --dry-run --summary
python "<skill-dir>/tools/sync_project_docs.py" . --dry-run --scaffold-dump work_scaffold.json --summary --json
```

`work_scaffold.json` 中每个目录条目都已按**校验器同口径**给出：

- `recommended_profile`（`standard` 或 `placeholder`）及 `profile_basis`；
- `inventory_files` 与 `inventory_subdirs`（已排除 `.` 开头隐藏项、根 `CLAUDE.md` 与 `.projdoc.toml` 排除目录）；
- `is_boundary`（boundary 目录的 `check_4` 自动判 N/A）；
- `precomputed_links`（`parent`、`children`、`tests` 的合法相对链接）。

## 2. 批量生成的质量底线

1. **严格使用校验器口径清单**：文件清单表与子目录表以 `inventory_files` / `inventory_subdirs` 为准，避免引入隐藏文件或被排除目录。
2. **禁止模板套话与跨文档复制粘贴**：系统角色段应引用本目录真实文件名/符号名（反引号包裹），不要对所有目录填充千篇一律的空泛话术。
3. **仅处理 `scan.worklist` 范围**：批量脚本不得覆盖已有且未变化的优质历史文档，除非用户明确要求全量重建。
4. **必须走完质量闸门**：
   - `python "<skill-dir>/tools/sync_project_docs.py" . --dry-run --summary --json` 查看 `validation.by_check` 与 `audit_failure_count`；
   - `python "<skill-dir>/tools/validate_doc.py" --audit-inventory . --json` 确认 0 漏文件 / 0 幽灵条目；
   - 首轮（`first_run == true`）无 strict 阻断，必须由调用方主动把 `audit_failure_count` 压低至 0（或通过 `[validation.expected_failures]` 显式登记已知例外）。
5. **抽样人工复核**：批量生成完成后，按顶层模块分层抽检至少 5–10 份核心目录文档，确认架构描述与关键符号准确无误，再执行 `--apply`。
