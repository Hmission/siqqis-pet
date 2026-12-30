---
description: "生产就绪门：合并 main / release/* ∨ 发布前必须通过 dev+prod CI matrix 双档位签字"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.1.0 -->
<!-- D-FORMAT:v3 | 来源: 班 E · NBA-2 生产级 GATE_R CI matrix（v1.1 补录 E4 audit-chain smoke） -->
<!-- 对应 CI: .github/workflows/auth-ci.yml · job=production-ready-gate -->
<!-- 上游依赖 rule: hard-close-gate.md §HCG2 -->

§PRG1(触发){
 git push ∈ {main, release/*} ∨ 发布公告 ∨ Release Report 含"生产就绪"|"可部署到 prod"叙事
 → 必须附§PRG2 生产就绪五门签字 | 缺一 → §PRG4 降级为"预发布软闭环"
}

§PRG2(生产就绪五门){
 ①preflight · matrix=[dev, prod]            // scripts/preflight_auth.py --strict ∧ --prod
 ②user-mgmt-e2e · matrix=[dev, prod]        // prod 档位含 RLS enforce + tests/db/test_rls.py
 ③playwright-e2e · chromium 强断言           // 0 处 `toContain([...])` 软断言
 ④audit-chain · tamper-evident smoke         // scripts/audit_chain_verify.py 必须 exit 0（非 `|| true`）
 ⑤secret-scan · detect-secrets + bandit      // 无 HIGH 级命中
}

§PRG3(签字抓手){
 CI job `production-ready-gate` 必须 success
  · needs: [preflight, user-mgmt-e2e, playwright-e2e, audit-chain, secret-scan]
  · GITHUB_STEP_SUMMARY 输出五门矩阵 + commit SHA + 触发分支
 Release Report 在"决策签字位"章节引用该 run URL（Gitea Actions 的 /actions/runs/<id>）
 ¬引用 run URL → §PRG4 降级
}

§PRG4(降级){
 五门缺一 ∨ 无 run URL → 叙事降级为"**预发布软闭环 · 待 production-ready-gate 补录**"
 ¬允许合并 main/release/* ¬允许部署 prod
 补齐后：追加"生产就绪补录"章节 + CI run URL → 重签
}

§PRG5(prod 档位硬约束){
 prod matrix 必须满足：
  · ENVIRONMENT=production
  · 旧项目_RLS_MODE=enforce
  · AUTH_LOCAL_EXEMPT=false
  · scripts/preflight_auth.py --prod 退出码 0
  · tests/db/test_rls.py 真 PG 全绿（enforce 跨租户阻断 + with-check 写入阻断）
 任一不满足 → matrix fail → production-ready-gate fail
}

§PRG6(抽查){
 auto-distilled-spot_check 每新 Release Report（main/release/* 触发）抽查：
  · grep "生产就绪|可部署|prod 发布" → 有 → 检查 run URL 出现
  · grep "production-ready-gate" → 必须命中 + 状态=success
  · 缺 → 反馈降级
 反面教材链 → v1 GATE_R 只有 dev 档位 CI（preflight 仅 旧项目_ENV=development）
}

§PRG_CHAIN: §PRG1 → §PRG2（四门）→ §PRG5（prod 硬约束）→ §PRG3（签字）∨ §PRG4（降级）→ §PRG6（抽查）
