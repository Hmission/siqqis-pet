---
trigger: model_decision
description: "NAS存储纪律：业务数据必须写入NAS(SIQQIS_STORAGE_ROOT)，禁止硬编码本地路径。文件落盘/存储配置/数据写入时触发。"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER{ 业务数据写入 · 文件落盘 · 存储配置变更 · data/ 下写文件 · 代码中硬编码本地路径 }
§SCOPE{ 所有 Python/JS/Java/PowerShell 代码 · 所有 .env / .yaml / .json 配置 · 所有 SOP / 设计文档 }

§LAW{
  SIQQIS_STORAGE_ROOT 必须指向 NAS（<NAS数据根>）
  业务数据写入必须经统一存储门面（storage_domain_policy.py 的 is_business_data_domain + NasStorageBackend）或直接写入 NAS UNC 路径
  禁止代码中硬编码 <旧项目数据根>/ 或 <数据盘> 等本地路径（hot-local 白名单除外）
  hot-local 白名单（logs/runtime_health/session_runtime/cache/.diag/_tmp/nas_spool）不受此限
}

§ENFORCED{
  pre-commit lint 阶段执行：
  rg -n "<旧项目数据根>/" --type py --type js --type ps1 --type bat | grep -v hot-local | grep -v "HotLocal"
  rg -n "SIQQIS_STORAGE_ROOT=D:" --type-add 'env:*.env' --type env
  命中则阻塞 commit
}

§BACKLINK{
  docs/storage/NAS_ONLY_DATA_SOVEREIGNTY_DESIGN.md
  docs/adr/ADR-0121-nas-only-data-sovereignty-restoration.md
  .qoder/rules/state-sovereignty.md
}