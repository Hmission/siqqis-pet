---
description: "走完整的工作区健康检查与提交编排（先检查、再分批；不顺手 commit）"
---

# /git治理

用户说“git 治理”时，按以下流程做工作区健康检查与提交编排，不要直接顺手 commit。

1. 读 `.qoder/skills/git-stage-isolation/SKILL.md`（精确路径暂存纪律）。
2. 三连诊断：`git status --short`、`git diff --stat`、`git log -10 --oneline`。
3. 把改动分桶：应入库 / 不入库（运行数据、密钥、临时产物）/ 需用户确认。
4. 四维风险评估：量级、秘密、跨模块、破坏性。
5. 给出分批方案 + 每批 commit message 草稿；禁止 `add .` / `add -A` / `commit -a` / `--no-verify` / `--force`。
6. 用户明确说“提交/推送”后再执行 `git add -- <精确路径>` / `git commit` / `git push`。
7. 提交后用 `git status` 与 `git log -1 --stat` 回读确认。
