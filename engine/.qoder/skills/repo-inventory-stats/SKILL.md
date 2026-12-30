---
name: repo-inventory-stats
description: >-
  Measures tracked file count and bytes (git ls-tree) plus textual line counts by language
  (git archive stream). Reports derived LOC for Python/TS/JS/CSS/HTML and Markdown+MDC.
  Use when the user asks for 代码量、文档量、仓库统计、全量统计、develop 分支体量、行数统计、
  或需要对比某 ref 的体积与可计行文本规模。
disable-model-invocation: false
version: "1.0.0"
---
<!-- D-FORMAT:v3 · 仓库体量/行数统计技能 · SSOT：scripts/repo_inventory_stats.py -->

# Skill: 仓库体量与文本行数统计

## 用途

对**任意 git 引用**（默认 `develop`）做两类只读度量：

1. **树体量**：`git ls-tree -r -l` → 跟踪文件数、总字节、顶层目录与扩展名 Top。
2. **文本行数**：`git archive` 流式解压 → 按扩展名归类行数；输出 **DERIVED**（程序源码六类 / 文档两类 / 全部可计行合计）。

不依赖仓库外工具（无需 cloc）。**不统计**工作区未提交的改动；统计对象为**指定 ref 的 git 树**。

## 固定入口（必须）

在仓库根或任意子目录执行（脚本自找 `git rev-parse --show-toplevel`）：

```bash
python .qoder/skills/repo-inventory-stats/scripts/repo_inventory_stats.py
```

默认 `mode=all`（先 `tree` 再 `lines`）。

常用：

```bash
# 与远端对齐后再量（可选）
python .qoder/skills/repo-inventory-stats/scripts/repo_inventory_stats.py --fetch --ref develop

# 只量某次提交
python .qoder/skills/repo-inventory-stats/scripts/repo_inventory_stats.py --ref eeb62ce06 all

# 只跑树体量或只跑行数
python .qoder/skills/repo-inventory-stats/scripts/repo_inventory_stats.py tree
python .qoder/skills/repo-inventory-stats/scripts/repo_inventory_stats.py lines
```

显式指定仓库根（例如在仓库外调用）：

```bash
python .qoder/skills/repo-inventory-stats/scripts/repo_inventory_stats.py --repo /path/to/旧项目 all
```

## 口径说明（汇报时必须交代）

| 项目 | 说明 |
|------|------|
| **程序 LOC（DERIVED 第一行）** | Python + TypeScript + TSX + JavaScript + CSS + HTML |
| **文档 LOC（DERIVED 第二行）** | Markdown + `.mdc` |
| **全量可计行文本** | 含 JSON / JSONL / YAML / 脚本等脚本内统计到的扩展名 |
| **跳过** | 常见二进制扩展名；单文件大于 `--max-blob`（默认 4MB）不计行 |
| **日志目录** | 规范上 `logs/**` 多未入库；**磁盘日志体积不在此脚本内** |

## Agent 执行约定

1. **优先直接运行脚本**，不要临时手写等价 Python；脚本路径以仓库根为锚：**`.qoder/skills/repo-inventory-stats/scripts/repo_inventory_stats.py`**。
2. 若用户要「当前远端 develop」，先 `--fetch` 再统计，并复读输出中的 **REF / COMMIT**。
3. 输出中的 **skipped_large / skipped_non_text** 需在汇报里一句话说明含义。
4. 本任务为只读；**不**因本 skill 跳过 `gate`（若会话契约要求首轮 gate，仍按 `governance-core.mdc`）。

## 维护

- 扩展名分类、DERIVED 口径变更：**只改** `scripts/repo_inventory_stats.py`，并在此 SKILL 的「口径说明」表同步一行。
