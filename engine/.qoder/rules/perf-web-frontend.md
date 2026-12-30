---
description: Web 前端性能治理铁律。触发词：静态资源、缓存、页面慢、刷新慢、首屏慢、字体体积、前端性能。
alwaysApply: false
version: "0.1"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->

§SCOPE: human_review/web_ui templates + static (shared域,read-only源码) + editing_center/ (前端源码SSOT) + static route cache headers

§CACHE{
  模板静态资源必须走 static_url('...')
  .js/.css 带 v= 路径 -> immutable 长缓存
  无 v= 仅作为兼容兜底，禁止作为主路径
}

§BUNDLE_CLEAN{
  human_review/web_ui/static/js 下 canvas-SharedWorkbenchModal-* 禁多 hash 并存提交
  build 链必须挂 clean_vite_orphan_chunks.py --apply
}

§CRITICAL_PATH{
  base.html 至少 preload: base.css + 常用字体(woff2)
  重型脚本（图表/可视化）禁阻塞注入，优先 defer 或动态加载
}

§FONTS{
  新增大字体必须同时给 woff2 子集方案
  @font-face 必须写 font-display: swap
  推荐 unicode-range 分片，避免首屏全量下载
}

§CSS_LAYER{
  页面样式入口分层（page entry css）优先于单巨型 css 直接硬绑
  关键页面应提供首屏 critical 骨架（布局不抖动）
}

§VERIFY{
  必跑 tests/web_ui/test_static_cache_headers.py
  至少做一次 py_compile（静态路由 + pre_commit + 主服务入口）
}

§COLD_START_WARMUP{
  来源: 2026-05-15 性能 SWAT — `/login/` 首次 6.25s(DB池+JWT懒加载)
  SSOT: `docs/performance/COLD_START_WARMUP_DESIGN.md`
  条款:
    1. 服务启动 lifespan 内必须预热以下模块（已在 `human_review/api/review_endpoints.py` 落地）：
       - DB 连接池: `database.bridges.common._ensure_pool()` → 触发 ThreadedConnectionPool lazy init
       - Auth 上下文: `auth.user_manager.get_user_manager()` → 触达 JWT 密钥加载 + auth 后端连接池
    2. 每个预热块独立 try/except，失败不阻塞服务启动但打 warning 日志
    3. 验证: 冷访问 `/login/` 首次 < 2s（排除网络延迟后的纯服务端处理时间）
    4. 治理: 新增模块的冷启动依赖必须同步在 lifespan 中注册预热
}

§TTFB_FIRST_PACKET{
  首包 TTFB 异常（典型 `/dispatch`）必须先做观测再做大改：服务端设 PERF_TIMING=1，
  读 `Server-Timing` 的 auth/render/total 分段；禁止在未观测前重构鉴权语义或扩大本地豁免。
  SSOT：`docs/platform/PERF_DISPATCH_TTFB_PLAN.md` · SOP：`docs/sop/PERF_DISPATCH_TTFB_SOP.md`
}

§LOCAL_SERVER_HARDENING{
  dev `:8001` 默认 `SIQQIS_COMPANION_SERVICES=off`；后台 companion 必须独立 runner 或显式 env 启用。
  dev/prod 启动入口默认 `USE_STANDALONE_EXECUTION_WORKER=1`；web 进程只入队不承载执行重任务。
  app 级压缩禁止实时压字体/图片/纹理；dev 默认 `旧项目_BROTLI_QUALITY=0`，prod 才启 q3。
  `/dispatch` 等首屏页面禁止同步加载 ECharts/tsParticles/Three 这类重型可视化库；必须 defer 或按需加载。
  runtime hygiene 的 `multiple_service_ports_open` / stale runtime pid 是 fail-loud，不得带脏运行时做性能结论。
  SSOT：`docs/platform/PERF_LOCAL_SERVER_HARDENING_PLAN.md` · SOP：`docs/sop/PERF_LOCAL_SERVER_HARDENING_SOP.md`
}

§SERVER_PULSE{
  服务器脉搏胶囊必须双挂载（`/dashboard` + `/settings/siqqis`）且同核心总线。
  调度动作必须白名单 + RBAC(system_admin) + 审计 JSONL 同流。
  过载保护统一读取 `config/governance_policy.json#server_pulse`，阈值不可硬编码散落多处。
  自动动作与人工动作都走 `execute_action`，禁止旁路写 env 后不留审计。
}

§SIQQIS{
  `/settings/siqqis` 首屏必须薄壳，重资产（Three/Chart/panels/vitals）仅允许 defer/idle/dynamic import。
  `/api/siqqis/situation` 必须走后台快照缓存，禁止请求时 subprocess 重算。
  同页实时链路优先单 WS fan-out，禁平行重复 WebSocket。
  验证最小集：`test_siqqis_critical_path_budget` + `test_siqqis_single_situation_fetch` + `test_siqqis_situation_fast_path`。
}
