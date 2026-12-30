---
description: "声明漂移 / 假稳识别：快照 TTL、checker 语义、worker 单实例"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.1.0 -->
<!-- D-FORMAT:v3 -->

§PSEUDO_STABILITY: 假稳 = **声明面**与**真相面**已漂移，但上层仍当作稳定。

§REF_SSOT: docs/platform/PSEUDO_STABILITY_GOVERNANCE_SSOT.md

§PROBE: `python scripts/governance/pseudo_stability_probe.py` → `data/governance/pseudo_stability_report.json`

§RULES{
  **健康快照**：凡写入 `data/**/*.json` 的运行态健康/心跳类输出，须带可解析的 `generated_at` 或 `updated_at`（ISO8601 UTC），并在 SSOT 或脚本内注明建议 TTL。
  **静态 checker**：凡对「函数是否存在」做 AST 扫描的 `*_checker.py`，须在模块 docstring 声明 `scan_pattern`（如 `def_only` / `facade_importlib`），若支持门面须在实现中包含 `importlib.import_module` 穿透或等价逻辑。
  **长生命 worker**：凡由启动脚本拉起的 `start_*_worker` / scheduler，须在启动层做去重或显式允许多实例并记录原因，避免 OS 层双实例与「单例」声明冲突。
}

§COST: 本规则 **不** alwaysApply；仅在治理/假稳/门禁相关任务时装填（§9.7）。
