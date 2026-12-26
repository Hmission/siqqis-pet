"""
Eggshell Defense Engine — 蛋壳防壁 · 传统攻击防护层

三层免疫架构：
  🥚 蛋壳层（Eggshell）—— 本模块 · 传统攻击 · pre-route阻断
  🦔 攻性防壁（Offensive）—— AI原生攻击 · in-route检测+反制
  🩺 自愈医师（Self-Heal）—— 内部异常 · 周期性巡检

六式：
  式一: input_sanitizer   — 输入清洗（SQL注入/XSS/命令注入/路径遍历）
  式二: security_headers  — 安全头注入（CSP/HSTS/X-Frame等）
  式三: csrf_guard        — CSRF防护
  式四: brute_force_guard — 暴力破解防护
  式五: request_body_guard— 请求体校验（大小/Content-Type/嵌套深度）
  式六: ssrf_guard        — SSRF防护（内网IP黑名单）

配置文件: config/firewall/eggshell.yaml
设计文档: docs/platform/SIQQIS_EGGSHELL_DEFENSE_DESIGN.md
ADR:      docs/adr/ADR-0039-eggshell-defense.md
测试免疫: docs/platform/SIQQIS_EGGSHELL_TEST_IMMUNE_ROADMAP.md

与攻性防壁联动:
  - egghell_blocked 事件写入 attack_log.jsonl
  - detector 读 eggshell 阻断日志参与 verdict_v2
  - immune_learner 交叉学习传统+AI攻击模式
"""

__version__ = "0.1.0"
__engine_id__ = "eng-eggshell-defense"
__engine_name__ = "蛋壳防壁引擎"

# 六式模块（按实施阶段逐步实装）
# from scripts.firewall.eggshell.input_sanitizer import InputSanitizer           # v0.2
# from scripts.firewall.eggshell.security_headers import SecurityHeadersInjector  # v0.2
# from scripts.firewall.eggshell.csrf_guard import CSRFGuard                      # v0.3
# from scripts.firewall.eggshell.brute_force_guard import BruteForceGuard         # v0.3
# from scripts.firewall.eggshell.request_body_guard import RequestBodyGuard       # v0.3
# from scripts.firewall.eggshell.ssrf_guard import SSRFGuard                      # v0.4
# from scripts.firewall.eggshell.immune_learner import EggshellImmuneLearner      # v0.4

# 中间件
# from api.middleware.eggshell_middleware import EggshellMiddleware               # v0.2
