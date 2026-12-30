---
description: 核心开发规范(精简版,领域条目见workflow-studio-norms.md)
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§N1(查工具): project_search.py --docs <词>→精确Read | ¬直接读INDEX.md
§N2(调查): --code <词> 查已有实现 | 设计决策先思考最佳实践
§N3(最佳实践): 不优先兼容 | 不兼容→告知用户
§N4(定位): --code/--block 精确到文件函数 | ¬全库grep
§N5(测试): tests/<领域>/ | 改services/agents/api/pipeline须带测试
§N6(产出): output/|data/|logs/ | ¬根目录
§N7(文档): docs/<module>/ | 改后 doc_governance_sync.py
§N8(单文件): <2000行 | >3000须拆分计划
§N9(禁止): git reset --hard|push --force|main直接开发 | 动生产数据→问用户
§N10(验证): 完成必告知: 重启?刷新?测试步骤? 假设用户是小白
§N11(前端UI): 同步更新 UI_DESIGN_QUICK_COLLAB.md
§N12(D格式): .md/SKILL/规划→D-FORMAT:v3(CCN) | 读文档瞄<!-- D-FORMAT:v3 -->→缺失则回归⑤标记→老龟治理压缩
§N13(脚本引导){
 python -c ∨ .tmp_*.py 涉业务数据(workflow/instance/agent/canvas)
 → 第一行: from utils.env_bootstrap import bootstrap; bootstrap()
 否则 StorageBridge 静默 JSON∧PG不可见 | 详见 database-norms.md
}
§N14(禁止止血){
 ¬"先止血后续清理" | 问题→行业最佳实践一次性根治
 迁移/重构→全链路闭合: 定义init→必有调用 | 删桥接→下游DI同步
 Pitfall: W44 bridge-zero删bridge.ts但6个context-menu DI init未调用→右键崩溃
}
§N15(浏览器测试){
 优先: chrome-devtools MCP + windows-desktop MCP
 MCP关闭→替代方案 | 两者都不满足→降级 cursor-ide-browser
 Pitfall: cursor内置浏览器卡死/超时
}
§N16(plana-HTTP-DoD){
 改 api/ 或 services/ 后以「网关进程已加载当前工作区」为前提再宣称 HTTP/浏览器验收；
 契约轮次：Lab Network 中 test-execution POST body 与 data/temp_workflow_plana_v2.json 对照
}
§N18(进程安全·铁律){
 §PROHIBIT_GLOBAL_KILL: Stop-Process python* -Force ≡ 核武器 | 绝对禁止无差别杀进程
 §REASON: workspace 有常驻 worker/server/daemon，乱杀 = 中断生产服务
 §ALLOWED: Stop-Process -Id <specific_pid> 且必须先确认该 PID 是本轮自己启动的
 §FILE_LOCK_PATTERN(共享文件被锁时):
   wrong: kill all python → free lock → write → restart
   right: write to sidecar file → merge explicitly when user approves
 §SIDECAR: 批量改写被其他进程持有的大文件 → 写 _tmp_*.jsonl 旁路 → 等用户确认后 merge
 §CHECK_BEFORE_KILL: 若必须操作 pid → Get-Process -Id <pid> 先确认是本轮自启的进程
 Pitfall: 2026-05-07 OCR batch 反复杀全局 python 进程打断其他 worker，根因是把"文件锁"当作环境问题而非设计缺陷
}
§N17(facade-monkeypatch){
 facade 模块（`_impl = importlib.import_module(".._body"); globals()|=vars(_impl)`）禁止直接 `monkeypatch.setattr(facade, ...)`
 → 正确做法: `from <pkg>.<name>_impl import _<body> as body; monkeypatch.setattr(body, "attr", ...)`
 原因: facade 复制 globals 后 body 内部调用绑定的是 body 自己的符号, patch facade 是哑操作
 豁免: 仅 fanout 类模块从 facade 静态 import 时, 加 `@pytest.mark.allow_facade_patch` 并双 patch (facade + body)
 自动拦截: tests/conftest_facade_guard.py 在运行时 pytest.fail 错误 patch
 Pitfall: v1 GATE_R 的 17 failed 里 14 条源于此, 反面教材见 USER_MGMT_MULTITENANT_RELEASE_REPORT_20260419.md §3.2
}
§N19(静态资源预压缩·铁律){
 §PROBLEM: nginx location ^~ /static/ 用 gzip_static on 直接提供 .gz/.br 预压缩文件
           Python 层 _STATIC_COMPRESSION_SKIP_FILES 跳过预压缩响应≠nginx 层生效
           → 改 CSS/JS 源码后浏览器仍收到旧 .gz/.br 内容（即使 ?v=mtime 刷新也无效）
 §REQUIRED: 修改 human_review/web_ui/static/ 或 editing_center/static/ 下任何 .css/.js 后必须执行：
   python human_review/web_ui/scripts/precompress_static_assets.py --all --extra-dir editing_center/static --extra-dir siqqis/static
 §VERIFY: 对比源码修改时间与 .gz/.br 文件时间，.gz/.br 必须晚于源码
 §SCOPE: 本规则适用于所有走 nginx static 路径的前端资源
 §PITFALL: 2026-06-01 创编输入卡片化 CSS 修改后被旧 .gz 覆盖，用户看到"未生效"假象
 §EXEMPT: 仅当文件已在 _STATIC_COMPRESSION_SKIP_FILES 且 nginx gzip_static off 时可豁免
}
