"""引擎顶层 legacy `services.*` 层（2026-12-12 链路修复 B 节附带的面级修复）。

为什么这个文件必须存在（不是可有可无的装饰）：
    `services/` 原先没有 `__init__.py`，是 PEP 420 命名空间包；而
    `king_console/services/`（intent_classifier）是**常规包**。
    PEP 420 规定：路径上靠前的命名空间目录只是“候选”，后面一旦出现同名常规包，
    常规包直接胜出。于是 `import services.model_usage_context` 会解析到
    `king_console.services`（里面没有该模块）→ ImportError。

    后果（实测）：`siqqis_core/services/siqqis/{blocks_body,nodes_body}.py` 加载失败，
    `siqqis_router._append_subrouter` 只打印一行就跳过 →
    /api/siqqis/{blocks*,cip*,evolution/history,evolution/speed,node*} 共 10 条
    路由**不存在**，请求直接落到 catch-all 代理 → 8888 关闭时 502。

    给 `services/` 加 `__init__.py` 后它是常规包，根目录在 sys.path 靠前即稳定胜出；
    `king_console/services` 只被 `king_console.services.intent_classifier` 这类
    全限定名引用，不受影响（已核对全仓）。

铁律依据：部分挂=半截链路（D-2），静默吞功能截肢必须收敛为“要么挂上、要么炸”。
"""