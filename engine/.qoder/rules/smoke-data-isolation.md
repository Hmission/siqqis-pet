---
description: 冒烟测试数据隔离规范 · smoke_ 前缀强制 · 每日自动清理 · 生产视图过滤 · 防测试污染
globs:
  - scripts/**/*.py
  - tests/**/*.py
  - api/**/*.py
  - data/**/*.json
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->
<!-- RULE_VERSION:1.0.0 -->
# 冒烟数据隔离规范

§SCOPE{ 所有 e2e / smoke / fixture 创建的租户 / 用户 / 项目 / 会话 / 规则草稿 }
§TRIGGER{ 测试脚本创建数据 · CI 跑集成测试 · 用户扫到"冒烟残留"时 }
§CONCEPT{ 测试数据与真实数据混置 → 用户视图污染 → 误判 bug 或真实数据被误删 · 解法：前缀约定 + 生产过滤 + 定时清理三件套 }

---

§NAMING_CONVENTION{
  所有冒烟 / e2e 测试创建的持久化实体必须以 `smoke_` 前缀开头：
  · smoke_tenant_YYYYMMDD_hhmmss_<short_uuid> · 租户
  · smoke_user_<purpose>_<short_uuid> · 用户
  · smoke_project_<testcase>_<seq> · 项目
  · smoke_session_<testid> · 会话

  临时脚本手测可以用 `smoke_manual_<date>` 前缀
  性能测试用 `smoke_perf_<scenario>` 前缀
}

§MANDATORY{
  (1) 创建端：
     · 所有 test fixture / smoke script 创建 tenant/user/project 时必须加 smoke_ 前缀
     · 违者 CI 阻塞（Lint 规则：grep `create.*tenant` 无 `smoke_` 字面量 → fail）

  (2) 读取端：
     · /api/admin/admin-tenants 默认过滤 `^smoke_` · 加 `?include_smoke=true` 才展示
     · UI 侧租户列表默认隐藏 smoke_ · 开发者工具栏提供 "显示 smoke 数据" 切换

  (3) 清理端：
     · scripts/ops/cron_cleanup_smoke.py 每日 03:00 跑
     · 清除条件：`smoke_` 开头 ∧ inactive > 24h ∧ member_count = 0 或 created_by=smoke_bot
     · 批次 ≤ 50 · 每批 commit · 软删（移 archive）而非硬删

  (4) 事故端：
     · 发现 smoke 数据被当真数据用 → 立即 archive · 补 audit log · 修清理规则
}

§BACKWARDS_COMPAT{
  历史遗留（无 smoke_ 前缀的测试数据）：
  · 一次性迁移脚本 scripts/ops/migrate_legacy_test_data.py
  · 按 created_at / name pattern / owner 启发式打 smoke_ 前缀
  · dry-run → 用户 confirm → 批量 rename
  · 落 ADR 记录迁移决策
}

§DB_CONSTRAINT{
  建议数据库层加 check constraint（可选，视存储）：
  · 若 tenant.metadata.is_smoke = true → name 必须以 smoke_ 开头
  · 若 created_by_type = 'test_fixture' → 必须 smoke_*
  · 违者 DB 拒绝 INSERT
}

§CI_LINT{
  PR 时跑：
  rg -n "create_tenant|Tenant\\(|tenant_id\\s*=" tests/ scripts/ | \\
    grep -v "smoke_\\|# smoke-ok" && exit 1
  意图：禁止测试代码创建非 smoke_ 前缀的 tenant
}

§SAFETY_RAIL{
  清理脚本必备：
  · 默认 dry-run · 需 --apply 才实际删
  · --apply 时交互确认（tty）或环境变量 SMOKE_CLEAN_CONFIRM=yes
  · 每次运行输出清单至 reports/smoke_cleanup_YYYYMMDD.log
  · 失败回滚：archive 不硬删 · 保留 30 天
}

§CLOSURE_GATE{
  「识别到」≠「已清」· 治理类任务收官三要素：

  (1) 跑 apply
      · 不许只 dry-run 就在验收文档写"完成"
      · dry-run 出清单 → 用户 / AI 确认 → --apply 真执行
      · 验收文档必须同时记录 `dry-run 清单` 和 `apply 后复查清单`

  (2) 复查清单必须为空（或只剩预期保留项）
      · 清后立即再跑一次 dry-run · 输出应为 `smoke: 0 · real: N`
      · 或：`curl /api/admin/admin-tenants` 确认 UI 实际返回已变
      · 两法任一做 · 不可省

  (3) 验收文档显式写"apply 已执行"
      · 不能只写"脚本已落盘"
      · 最小模板：
          - 扫到 N · 识别 X smoke + Y real
          - --apply 已执行 · 软删 X 条 · 日志 reports/smoke_cleanup_<ts>.log
          - 复查：剩 Y real · UI 实测 <endpoint> 返回 Y 条

  违背任一条 = 冷尾巴 · 迟早被用户截图再问一次"怎么还有？"
  守卫：§HCG · 凡 smoke / cleanup 类 PR 收官前必经此门。
}

§FAIL_MODE_SAMPLES{
  案例 2026-04-20 · /settings/people 租户列表大量冒烟残留污染
  · 无命名约定 → 无法批量过滤
  · 无定时清理 → 累积到肉眼可见
  · 真实租户"旧项目-main"混在 smoke 堆里 · 误判为 bug
  修复路径：此规则 + scripts/ops/cleanup_smoke_tenants.py + API 过滤

  案例 2026-04-21 · A2 冷尾巴：dry-run 当收尾 · 14 条残留仍在 UI
  · 验收文档写"扫到 17 · 识别 14 · 保留 3"但**忘跑 --apply**
  · 用户第二天再刷 /settings/people 看到同样 14 条 · "怎么还有这么多假租户？"
  · 根因：把"会识别 + 有脚本"误当作"已清干净"
  修复路径：§CLOSURE_GATE 强制区分"识别到"和"已清"两态 · 必须 apply 后人工/自动核对空列表再收官
}

§CROSS_REF{
  · scripts/ops/cleanup_smoke_tenants.py（一次性清理）
  · scripts/ops/cron_cleanup_smoke.py（每日 cron）
  · api/admin_tenants_endpoints.py（include_smoke 参数）
  · ADR-0009-settings-people-contract-and-ux-gate.md（决策录）
}
