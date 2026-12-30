---
name: project-init-governance
description: Initialize project governance framework for new projects. Use when the user says "初始化项目治理", "project init governance", "项目治理初始化", "对新项目执行治理初始化", "project governance setup", or similar phrases.
disable-model-invocation: true
version: "1.0.0"
---

<!-- D-FORMAT:v3 | 鏈枃妗ｅ凡涓篋鏍煎紡銆傛湭鏍囪鏂囨。搴旀寜governance_policy.json#doc_format鍘嬬缉鍚庢爣璁?-->

# Project Initialization Auto-Governance

This skill initializes a complete governance framework for new projects. **Execute multi-round dialogue first** (persona, optional capabilities, governance dimensions), each question with **best-practice recommendations** and options, then create Git/docs/dirs/rules/scripts per user choices.

## When to Use

- **Chinese**: "初始化项目治理", "项目治理初始化", "对新项目执行治理初始化"
- **English**: "project init governance", "project governance setup", "initialize project governance"

## Toolkit Location

**治理工具包路径**：`<工具包目录>/`（若本机工具包放在其他路径，以实际路径为准；初始化时从该目录复制模板到目标项目。）

Key docs: `PROJECT_INIT_GOVERNANCE.md` (section 零 for dialogue flow), `GOVERNANCE_DIMENSIONS_AND_OPTIONAL_PLANNING.md`, `rules-templates/persona-placeholders.md`, `optional/OPTIONAL_RULES_AND_SCRIPTS.md`, `optional/PRE_COMMIT_README.md`.

## Instructions

### Step 0: Multi-Round Dialogue (Execute First)

Read toolkit `PROJECT_INIT_GOVERNANCE.md` section **零、多轮对话与能力适配** and `GOVERNANCE_DIMENSIONS_AND_OPTIONAL_PLANNING.md`. Then run the following in order. **Every question must include a short best-practice recommendation before options.**

#### 0.1 Persona (4 questions)

1. **"您希望 AI 怎么称呼您？"** — Best practice: 固定称呼有利于行为一致。Options: ① 用户（推荐汇报风） ② 您（通用） ③ 老板/主人 ④ 自定义。 **If user says "用用户智能体那套"**: skip all 4, copy toolkit `rules-templates/persona-preset-dawang.mdc` → target project `ide/rules/persona.mdc` and go to 0.2.
2. **"您希望 AI 自称什么？"** — Best practice: 自称与称呼搭配更自然。Options: ① 奴家 ② 我 ③ 小助手 ④ 自定义.
3. **"希望 AI 的整体风格？"** — Options: ① 汇报风 ② 专业简洁 ③ 活泼可爱 ④ 中性技术助手.
4. **"是否保留兜底小结（改了什么、您要做什么、怎样算成功、风险）？"** — Best practice: 强烈推荐保留。Options: ① 保留（推荐） ② 不保留.

**Generate persona.mdc**: Replace placeholders in toolkit `rules-templates/persona.mdc.template` using `rules-templates/persona-placeholders.md`, write to target project `ide/rules/persona.mdc`.

#### 0.2 Project optional capabilities (each with importance line, then Yes/No)

- 画布/工作流/节点类开发？ 建议：含可视化编排时强烈建议启用。 → Yes: copy workflow-studio-norms, execution-mode-input-rules 等.
- 接入多种 API/第三方服务？ 建议：多厂商时建议统一测试策略与响应解析。 → Yes: provide add-api-provider Skill reference.
- 数据/模板迁移？ 建议：先影响分析→迁移脚本→dry-run。 → Yes: provide data-migration Skill reference.
- 严格的代码规范与提交前检查？ 建议：推荐团队项目启用。 → Yes: copy check_code_norms, check_doc_code_consistency, pre-commit 增强, run_governance_pipeline 说明或模板.
- 长期沉淀经验（常见坑、度量）？ 建议：利于新对话加载与月底复盘。 → Yes: enable long-memory template and metrics rules/scripts.

#### 0.3 Governance dimensions (importance + 3-way choice)

Show table from toolkit `GOVERNANCE_DIMENSIONS_AND_OPTIONAL_PLANNING.md`. For each dimension: state why it matters and risk of skipping, then user chooses **本次启用 / 仅提醒我后续考虑 / 暂不需要**. Per choice: copy templates or add to "建议后续考虑的维度" list.

#### 0.4 Output summary

- List "已为您启用：xxx".
- If any "仅提醒": output "建议您后续考虑的维度：xxx" and point to GOVERNANCE_DIMENSIONS_AND_OPTIONAL_PLANNING.md.

---

### Step 1: Determine Target Project

- **Default**: Current Cursor workspace root
- **Specified**: If user says "对 `<路径>` 执行初始化", use that path

### Step 2: Environment Detection

```bash
git --version
git rev-parse --git-dir 2>/dev/null
```

- Git not installed: Skip all Git steps, continue rest
- Git installed, repo not init: Run Git init steps
- Git init done: Check branch, create `develop` if needed

### Step 3: Git Initialization (Optional, only if Git installed)

1. `git init`
2. Prompt for `user.name` / `user.email` if not set
3. Copy toolkit `optional/.gitignore` to project root
4. `git add . && git commit -m "chore: 初始化项目"`
5. `git checkout -b develop`
6. Optional: `git config core.hooksPath .githooks`, copy toolkit `optional/pre-commit` to project `.githooks/pre-commit`

### Step 4: Documentation System

1. `mkdir -p docs/platform docs/_cursor_session`
2. Copy from toolkit `doc-templates/`: DOC_MANAGEMENT.md, CURSOR_DOC_USAGE.md, INDEX.md, platform/IMPLEMENTATION_ORDER.md; optional platform/CURSOR_AGENT_MEMORY.md

### Step 5: Development Norms and Directories

1. `mkdir -p tests output scripts data logs`
2. Copy toolkit `optional/CODEBASE_INDEX_TEMPLATE.md` → project `CODEBASE_INDEX.md`
3. Optional: create `.cursorignore` with basic exclusions

### Step 6: Cursor Rules

1. `mkdir -p ide/rules`
2. **Persona**: From Step 0.1 — either copy toolkit `persona-preset-dawang.mdc` → `persona.mdc` or generate from toolkit `persona.mdc.template` + placeholder replacement (see `persona-placeholders.md`).
3. **Base rules** (copy from toolkit `rules-templates/`): `cursor-session-memory.mdc`, `dev-norms.mdc`, `conflict-resolution.mdc`, `git-workflow.mdc`, `doc-read-and-module.mdc`, `README.md`.
4. **Do not copy**: `tone-and-greeting.mdc` (deprecated), `cursor-fix-workflow.mdc` (merged into optional debug-best-practices).
5. **Optional rules**: Per Step 0.2 choices, copy from toolkit or reference project (see toolkit `optional/OPTIONAL_RULES_AND_SCRIPTS.md`).

### Step 7: Document Governance Scripts

1. `mkdir -p scripts`
2. Copy from toolkit `script-templates/`: `doc_governance_sync.py`, `add_relates_and_section.py`, `sync_module_readmes.py`
3. If user chose strict checks (0.2): add or reference run_governance_pipeline, check_code_norms, check_doc_code_consistency; optional enhanced pre-commit (see toolkit `optional/PRE_COMMIT_README.md`).

### Step 8: Finalization

1. Run `python scripts/governance/doc_governance_sync.py` if present
2. Complete checklist in toolkit PROJECT_INIT_GOVERNANCE.md §7.2
3. Output "已为您启用：xxx" and, if any, "建议您后续考虑的维度：xxx"
4. If Git initialized: commit with message "chore: 完成项目治理框架初始化"

## Key Principles

1. **Multi-round dialogue first**: Persona 4 Qs (with best-practice text) → optional capabilities (with importance) → governance dimensions (importance + 3-way choice). Never ask without giving a recommendation.
2. **develop is main branch**: All feature/bugfix/docs branches from `develop`.
3. **Graceful degradation**: No Git → skip Git steps; optional rules/scripts only if user chose them.
4. **Persona**: Either preset "用户智能体" or template replacement; never copy tone-and-greeting.
5. **All paths above**: Copy from **toolkit** (<工具包目录>/ or actual path) into **target project** (current workspace or user-specified path).
