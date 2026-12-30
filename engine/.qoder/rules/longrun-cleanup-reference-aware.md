---
description: "长跑清理反删护栏：清理/归档/_trash/longrun cleanup 等关键词触发时必须"reference-aware"。"
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->
<!-- RULE_VERSION:1.0.0 -->

# longrun cleanup 必须引用感知

§TRIGGER{ 长跑清理|longrun cleanup|陈旧归档|stale execution 清理|_trash 归档|execution 目录清理 }

§PRINCIPLE{
 清理脚本绝不可仅凭 mtime/size 判定"陈旧" → 必须先构建"活跃引用保护集" → 命中即放行
 活跃引用源 (硬依赖·至少): data/dispatch/projects/**/*.json | data/review/pending_tasks/**/*.json
 保护键域 (至少): execution_id | dispatch_task_id | task_id | active_execution_id | linked_execution_id | resume_step_id
}

§STEP{
 1. 扫活跃 dispatch/review → 抽出所有 id/名称/路径段 → 构建 refs: set[str]
 2. 对每份候选文件/目录: 名称·父目录·路径 segment 任一命中 refs → 跳过
 3. 非命中再按 mtime/age 判陈旧 → 移入 _trash/YYYY-MM-DD/... (不得直接 unlink)
 4. 出具审计清单: data/_governance/longrun_cleanup_<ts>.json (including protected_skipped + archived)
}

§BAN{
 ⛔ 绝不跨活跃引用 unlink | 仅 mtime 判陈旧 | 静默归档 (必须写审计)
 ⛔ 并发清理时复用陈旧 refs 快照 → 每次清理都必须重建保护集
}

§REGRESSION{
 原 tests/governance/test_longrun_chain_cleanup.py 最小回归未落地（2026-11-24 复核）；以下断言仍是清理脚本的验收口径:
  - 活跃 dispatch 引用的 execution 目录必须被保护
  - pending review 任务文件必须被保护
 修改清理脚本必须同步跑该测试
}

§ROUTE{ business_plumber | git-governor }
§REF{
 scripts/governance/longrun_chain_cleanup.py
 旧项目-mvp:data/_governance/act-dfba-film-contract-2026-04-22_l4_closure.md
}
